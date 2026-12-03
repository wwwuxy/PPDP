#!/usr/bin/env python3
"""Independently audit the task rows, numerical substitutions and exact inputs."""
from __future__ import annotations

import argparse
import csv
import ctypes as ct
import ctypes.util
import functools
import hashlib
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import torch
from transformers import AutoTokenizer

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[3]
SUPPLEMENT = HERE.parents[1] / "review_supplement_20261202"
LOCAL = HERE / "local"
CORPORA = ("wikitext2_test", "tinyshakespeare")
VARIANTS = ("fp32", "bf16", "fp16", "e5m2", "int8", "p32_es2")
FLOAT_DTYPES = {"bf16": torch.bfloat16, "fp16": torch.float16, "e5m2": torch.float8_e5m2}

sys.path.insert(0, str(SUPPLEMENT / "accuracy"))
from verify_accuracy import independent_encode, posit_integer  # noqa: E402


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def read_rows(path):
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def verify_windows(windows):
    tokenizer = AutoTokenizer.from_pretrained(SUPPLEMENT / "local/models/Qwen3-0.6B", local_files_only=True)
    targets = {}
    for corpus in CORPORA:
        data = windows[corpus]
        path = WORKSPACE / data["source"]
        assert digest(path) == data["sha256"]
        ids = tokenizer(path.read_bytes().decode("utf-8"), add_special_tokens=False, verbose=False)["input_ids"]
        count, cutoff, length = len(ids), len(ids) // 10, 96
        assert (count, cutoff) == (data["token_count"], data["calibration_cutoff"])
        occupied = set()
        for split, low, high, size in (("calibration", 0, cutoff, 4), ("evaluation", cutoff, count, 8)):
            assert len(data[split]) == size
            rng = np.random.Generator(np.random.PCG64(data["seed"]))
            for i, window in enumerate(data[split]):
                start, index = window["start"], window["index"]
                assert i == index
                left = low + (high - low) * i // size
                right = low + (high - low) * (i + 1) // size
                expected = ((left + right - length) // 2 if split == "calibration"
                            else int(rng.integers(left, right - length + 1)))
                assert start == expected
                positions = set(range(start, start + length))
                assert not occupied.intersection(positions)
                occupied.update(positions)
                assert window["tokens"] == ids[start:start + length]
                if split == "evaluation":
                    targets.update({(corpus, index, j): (token, start)
                                    for j, token in enumerate(window["tokens"][1:], 1)})
    return targets


def token_groups(path, targets, expected_scope, variants):
    groups = defaultdict(dict)
    for row in read_rows(path):
        assert row["scope"] == expected_scope
        key = (row["corpus"], int(row["window"]), int(row["position"]))
        target, start = targets[key]
        assert target == int(row["target"]) and start == int(row["start"])
        output, nll = int(row["prediction"]), float(row["nll"])
        assert 0 <= output < 151936 and math.isfinite(nll) and nll >= 0
        variant = row["variant"]
        assert key not in groups[variant]
        groups[variant][key] = (target, output, nll)
    assert set(groups) == set(variants)
    assert all(group.keys() == targets.keys() for group in groups.values())
    return groups


def close(observed, expected):
    assert math.isclose(float(observed), expected, rel_tol=5e-13, abs_tol=5e-15), (observed, expected)


def verify_aggregate(row, candidates, reference):
    case, window = row["corpus"], row.get("window")
    keys = [k for k in candidates if (case == "pooled" or k[0] == case)
            and (window is None or k[1] == int(window))]
    triples, controls = [candidates[k] for k in keys], [reference[k] for k in keys]
    n, mean = len(keys), statistics.fmean(item[2] for item in triples)
    correct = sum(y == pred for y, pred, _ in triples)
    ref_correct = sum(y == pred for y, pred, _ in controls)
    assert int(row["labels"]) == n and int(row["top1_correct"]) == correct
    assert int(row["top1_flips_vs_fp32"]) == sum(a[1] != b[1] for a, b in zip(triples, controls))
    close(row["nll"], mean)
    close(row["ppl"], math.exp(mean))
    close(row["top1_accuracy"], correct / n)
    close(row["delta_nll_vs_fp32"], statistics.fmean(a[2] - b[2] for a, b in zip(triples, controls)))
    close(row["delta_top1_pp_vs_fp32"], 100 * (correct - ref_correct) / n)


def verify_logits(scope, groups):
    for variant, records in groups.items():
        for corpus in CORPORA:
            target, prediction, nll = records[(corpus, 0, 1)]
            logits = np.load(LOCAL / f"logits-{scope}-{variant}-{corpus}.npy")
            assert logits.dtype == np.float32 and logits.shape == (151936,)
            max_logit = float(logits[prediction])
            assert int(np.argmax(logits)) == prediction
            partition = math.fsum(math.exp(float(logit) - max_logit) for logit in logits)
            close(nll, math.log(partition) + (max_logit - float(logits[target])))
    return len(groups) * len(CORPORA)


cached_decode = functools.lru_cache(maxsize=65536)(posit_integer)


def round_p32_product_grid(value):
    if value == 0:
        return 0
    mag = abs(value) >> 149
    # Product grid uses 2^-298. Retain the discarded fraction in threshold tests.
    if mag < cached_decode(1):
        rounded = 1
    elif mag >= cached_decode(0x7fffffff):
        rounded = 0x7fffffff
    else:
        lo, hi = 1, 0x7fffffff
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if cached_decode(mid) <= mag:
                lo = mid
            else:
                hi = mid
        boundary = cached_decode(2 * lo + 1, 33) << 149
        rounded = lo if abs(value) < boundary or (abs(value) == boundary and lo % 2 == 0) else hi
    return rounded if value > 0 else (1 << 32) - rounded


def exact_p32_dot(a, w):
    accumulator = 0
    for x, y in zip(a, w):
        combined = cached_decode(int(x)) * cached_decode(int(y)) + (cached_decode(accumulator) << 149)
        accumulator = round_p32_product_grid(combined)
    return np.float32(math.ldexp(float(cached_decode(accumulator)), -149))


def verify_kernel(scope, counts, settings, variant, old_kernel, fmaf):
    dots, exact_posit, p32_encodings = 0, 0, 0
    for name, info in counts.items():
        _, features = settings[name]["shape_out_in"]
        assert info["activation_values"] == 16 * 96 * features
        assert info["weight_values"] == math.prod(settings[name]["shape_out_in"])
        assert info["calls"] > 0
        with np.load(LOCAL / f"kernel-{scope}-{variant}-{name}.npz") as sample:
            x, original_w = sample["x"], sample["w_original"]
            a, w, out = sample["a"], sample["w"], sample["out"]
            assert float(sample["sx"]) == settings[name]["activation"]
            if variant == "fp32":
                assert np.array_equal(a, x) and np.array_equal(w, original_w)
            elif variant in FLOAT_DTYPES:
                dtype = FLOAT_DTYPES[variant]
                for changed, original in ((a, x), (w, original_w)):
                    rounded = torch.from_numpy(original).to(dtype).to(torch.float32).numpy()
                    assert np.array_equal(changed.view(np.uint32), rounded.view(np.uint32))
            elif variant == "int8":
                for changed, original, scale in ((a, x, sample["sx"]), (w, original_w, sample["sw"][:, None])):
                    assert np.array_equal(changed, np.rint(original.astype(np.float64) / scale).clip(-127, 127))
            else:
                for changed, original in ((a, x), (w, original_w)):
                    indices = np.linspace(0, changed.size - 1, 31, dtype=np.int64)
                    assert all(int(changed.flat[i]) == independent_encode(int(original.view(np.uint32).flat[i]))
                               for i in indices)
                    p32_encodings += len(indices)
            for i, row in enumerate(a):
                for j, col in enumerate(w):
                    if variant == "p32_es2" and i == j:
                        expected = exact_p32_dot(row, col)
                        exact_posit += 1
                    elif variant == "p32_es2":
                        expected = old_kernel.p32(x[i:i + 1], original_w[j:j + 1])[0].astype(np.float32)[0]
                    elif variant == "int8":
                        exact = sum(int(v) * int(q) for v, q in zip(row, col))
                        assert -(2**31) <= exact < 2**31
                        expected = np.float32((float(exact) * float(sample["sx"])) * float(sample["sw"][j]))
                    else:
                        running = 0.0
                        for v, q in zip(row, col):
                            running = fmaf(float(v), float(q), running)
                        expected = np.float32(running)
                    assert out[i, j].view(np.uint32) == expected.view(np.uint32), (scope, variant, name, i, j)
                    dots += 1
    return dots, exact_posit, p32_encodings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scopes", nargs="*", default=["down_proj", "layer0_linear"])
    args = parser.parse_args()
    manifest = json.loads((HERE / "run-manifest.json").read_text())
    for file, expected in manifest["sha256"].items():
        assert digest(WORKSPACE / file) == expected, file
    targets = verify_windows(json.loads((HERE / "windows.json").read_text()))
    framework = token_groups(HERE / "framework-tokens.csv", targets, "framework", ["fp32"])
    cases = {"framework": {"target_rows": len(targets), "logits_checked": verify_logits("framework", framework)}}
    calibration = json.loads((HERE / "calibration.json").read_text())
    libm = ct.CDLL(ctypes.util.find_library("m"))
    libm.fmaf.argtypes = [ct.c_float] * 3
    libm.fmaf.restype = ct.c_float
    from run_accuracy import Kernel
    old_kernel = Kernel()
    for scope in args.scopes:
        path = HERE / f"{scope}-tokens.csv"
        groups = token_groups(path, targets, scope, VARIANTS)
        ref = groups["fp32"]
        table_rows = 0
        for suffix, expected_rows in (("summary", 18), ("windows", 96), ("framework-control", 1)):
            aggregates = read_rows(HERE / f"{scope}-{suffix}.csv")
            assert len(aggregates) == expected_rows
            for row in aggregates:
                assert row["scope"] == scope
                candidates = framework["fp32"] if suffix == "framework-control" else groups[row["variant"]]
                verify_aggregate(row, candidates, ref)
            table_rows += len(aggregates)
        counts = json.loads((HERE / f"{scope}-projection-counts.json").read_text())
        audit = [verify_kernel(scope, counts[variant], calibration, variant, old_kernel, libm.fmaf)
                 for variant in VARIANTS]
        dots, exact, encodings = map(sum, zip(*audit))
        cases[scope] = {"target_rows": len(targets) * len(VARIANTS), "aggregation_rows": table_rows,
                        "logits_checked": verify_logits(scope, groups), "projection_dots_checked": dots,
                        "posit_dots_independent_integer_check": exact,
                        "posit_operand_encodings_independent_check": encodings}
    extensions = {".csv", ".npy", ".npz"}
    outputs = [f for f in HERE.iterdir() if f.suffix == ".csv" and
               (f.name.startswith("framework-") or any(f.name.startswith(s + "-") for s in args.scopes))]
    outputs.extend(f for f in LOCAL.iterdir() if f.suffix in extensions and
                   ("-framework-" in f.name or any(f"-{s}-" in f.name for s in args.scopes)))
    outputs += [HERE / f"{scope}-projection-counts.json" for scope in args.scopes]
    outputs.append(Path(__file__).resolve())
    report = {"status": "pass", "inputs_and_build_hashes_checked": len(manifest["sha256"]) + len(CORPORA),
              "distinct_scored_labels": len(targets), "cases": cases,
              "sha256": {str(f.relative_to(HERE)): digest(f) for f in sorted(outputs)}}
    suffix = "" if len(args.scopes) == 2 else "-" + "-".join(args.scopes)
    (HERE / f"verification{suffix}.json").write_text(json.dumps(report, sort_keys=True, indent=2) + "\n")
    print({k: v for k, v in report.items() if k != "sha256"})


if __name__ == "__main__":
    main()
