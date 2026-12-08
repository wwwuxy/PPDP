#!/usr/bin/env python3
"""Audit Gemma label provenance, scores, sampled logits and projection arithmetic."""
from collections import defaultdict
import ctypes
from ctypes.util import find_library
import json
import math
from pathlib import Path

import numpy as np
from transformers import AutoTokenizer

from run import HERE, LOCAL, MODEL, SCOPE, WORKSPACE, digest
import verify_task_accuracy as audit
from run_accuracy import Kernel


def verify_windows(windows):
    tokenizer = AutoTokenizer.from_pretrained(MODEL, local_files_only=True)
    targets = {}
    for corpus, spec in windows.items():
        path = WORKSPACE / spec["source"]
        assert spec["sha256"] == digest(path)
        ids = tokenizer(path.read_text(), add_special_tokens=False, verbose=False)["input_ids"]
        cutoff = len(ids) // 10
        assert len(ids) == spec["token_count"] and cutoff == spec["calibration_cutoff"]
        occupied = set()
        rng = np.random.Generator(np.random.PCG64(spec["seed"]))
        for split, count, first, last in (("calibration", 4, 0, cutoff), ("evaluation", 8, cutoff, len(ids))):
            assert len(spec[split]) == count
            for index, window in enumerate(spec[split]):
                begin = first + index * (last - first) // count
                end = first + (index + 1) * (last - first) // count
                start = (begin + (end - begin - 96) // 2 if split == "calibration"
                         else int(rng.integers(begin, end - 96 + 1)))
                positions = set(range(start, start + 96))
                assert window["index"] == index and window["start"] == start
                assert not occupied.intersection(positions) and window["tokens"] == ids[start:start + 96]
                occupied.update(positions)
                if split == "evaluation":
                    for token_index, token in enumerate(ids[start + 1:start + 96], 1):
                        targets[corpus, index, token_index] = token, start
    assert len(targets) == 1520
    return targets


def verify_scores(path, targets, scope, variants, vocab):
    scores = defaultdict(dict)
    for row in audit.read_rows(path):
        key = row["corpus"], int(row["window"]), int(row["position"])
        variant, prediction, nll = row["variant"], int(row["prediction"]), float(row["nll"])
        target, start = targets[key]
        assert row["scope"] == scope and variant in variants and key not in scores[variant]
        assert int(row["target"]) == target and int(row["start"]) == start
        assert 0 <= prediction < vocab and math.isfinite(nll) and nll >= 0
        scores[variant][key] = target, prediction, nll
    assert set(scores) == set(variants) and all(group.keys() == targets.keys() for group in scores.values())
    for variant, group in scores.items():
        for corpus in audit.CORPORA:
            logits = np.load(LOCAL / f"logits-{scope}-{variant}-{corpus}.npy")
            target, prediction, nll = group[corpus, 0, 1]
            assert logits.shape == (vocab,) and logits.dtype == np.float32 and np.isfinite(logits).all()
            assert int(np.argmax(logits)) == prediction
            peak = float(logits[prediction])
            expected = peak - float(logits[target]) + math.log(
                math.fsum(math.exp(float(value) - peak) for value in logits)
            )
            audit.close(nll, expected)
    return scores


def main():
    manifest = json.loads((HERE / "run-manifest.json").read_text())
    for path, expected in manifest["sha256"].items():
        assert digest(WORKSPACE / path) == expected, path
    targets = verify_windows(json.loads((HERE / "windows.json").read_text()))
    vocab = manifest["vocab_size"]
    assert vocab == 262144
    framework = verify_scores(HERE / "framework-tokens.csv", targets, "framework", ["fp32"], vocab)
    variants = audit.VARIANTS
    scores = verify_scores(HERE / f"{SCOPE}-tokens.csv", targets, SCOPE, variants, vocab)
    metrics = 0
    for suffix, count in (("summary", 18), ("windows", 96), ("framework-control", 1)):
        rows = audit.read_rows(HERE / f"{SCOPE}-{suffix}.csv")
        assert len(rows) == count
        for row in rows:
            assert row["scope"] == SCOPE
            variant_scores = framework["fp32"] if suffix == "framework-control" else scores[row["variant"]]
            audit.verify_aggregate(row, variant_scores, scores["fp32"])
        metrics += count

    calibration = json.loads((HERE / "calibration.json").read_text())
    counts = json.loads((HERE / f"{SCOPE}-projection-counts.json").read_text())
    libm = ctypes.CDLL(find_library("m"))
    libm.fmaf.argtypes = [ctypes.c_float] * 3
    libm.fmaf.restype = ctypes.c_float
    audit.LOCAL = LOCAL
    kernel = Kernel()
    checked = [audit.verify_kernel(SCOPE, counts[variant], calibration, variant, kernel, libm.fmaf)
               for variant in variants]
    dots, exact, encodings = map(sum, zip(*checked))
    outputs = [*HERE.glob("*.csv"), *LOCAL.glob("*.npy"), *LOCAL.glob("*.npz"),
               HERE / f"{SCOPE}-projection-counts.json", Path(__file__)]
    report = {
        "status": "pass", "input_hashes_verified": len(manifest["sha256"]) + len(audit.CORPORA),
        "distinct_scored_labels": len(targets), "format_result_rows": len(variants) * len(targets),
        "framework_control_rows": len(targets), "aggregation_rows": metrics,
        "sampled_logits_audited": (len(variants) + 1) * len(audit.CORPORA),
        "sampled_projection_dots": dots, "exact_posit_dots": exact, "exact_posit_encodings": encodings,
        "sha256": {str(path.relative_to(HERE)): digest(path) for path in sorted(outputs)},
    }
    (HERE / "verification.json").write_text(json.dumps(report, indent=2) + "\n")
    print({key: value for key, value in report.items() if key != "sha256"})


if __name__ == "__main__":
    main()
