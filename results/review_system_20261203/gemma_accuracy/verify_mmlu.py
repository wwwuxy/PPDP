#!/usr/bin/env python3
"""Audit sample provenance and paired multiple-choice metrics."""
from collections import Counter, defaultdict
import csv
import json
import math
from pathlib import Path
from statistics import fmean

import numpy as np
from transformers import AutoTokenizer

from run import HERE, MODEL, WORKSPACE, digest, task
from run_mmlu import ARTIFACT, LETTERS, SOURCE, SUBJECTS


def read_csv(path):
    with path.open(newline="") as file:
        return list(csv.DictReader(file))


def near(a, b):
    assert math.isclose(float(a), float(b), rel_tol=5e-13, abs_tol=5e-15), (a, b)


def main():
    manifest = json.loads((HERE / "mmlu-manifest.json").read_text())
    for path, expected in manifest["sha256"].items():
        assert digest(WORKSPACE / path) == expected
    corpus_manifest = json.loads((HERE / "run-manifest.json").read_text())
    for source, fingerprint in manifest["sha256"].items():
        if source in corpus_manifest["sha256"]:
            assert fingerprint == corpus_manifest["sha256"][source], source
    inputs = json.loads((HERE / "mmlu-inputs.json").read_text())
    assert inputs["sha256"] == digest(SOURCE)
    source_rows = json.loads(SOURCE.read_text())
    samples = inputs["samples"]
    assert len(samples) == 48 and Counter(row["subject"] for row in samples) == dict.fromkeys(SUBJECTS, 12)
    tokenizer = AutoTokenizer.from_pretrained(MODEL, local_files_only=True)
    for i, subject in enumerate(SUBJECTS):
        eligible = [index for index, row in enumerate(source_rows) if row["subject"] == subject]
        expected = sorted(map(int, np.random.Generator(np.random.PCG64(inputs["seed"] + i))
                              .choice(eligible, size=12, replace=False)))
        assert [row["source_index"] for row in samples if row["subject"] == subject] == expected
    for item in samples:
        original = source_rows[item["source_index"]]
        assert original["answer"] == item["target"] and original["subject"] == item["subject"]
        lines = [f"Question: {original['question']}",
                 *(f"{letter}. {choice}" for letter, choice in zip(LETTERS, original["choices"])), "Answer:"]
        prompt = "\n".join(lines)
        for i, letter in enumerate(LETTERS):
            assert tokenizer.encode(prompt + " " + letter, add_special_tokens=False) == [
                *item["prompt_tokens"], item["option_tokens"][i]]

    by_index = {item["source_index"]: item for item in samples}
    variants = ("framework", *task.VARIANTS)
    groups = defaultdict(dict)
    for row in read_csv(HERE / "mmlu-results.csv"):
        index, variant = int(row["source_index"]), row["variant"]
        assert variant in variants and index not in groups[variant]
        assert row["subject"] == by_index[index]["subject"] and row["target"] == LETTERS[by_index[index]["target"]]
        scores = [float(row[f"logp_{letter}"]) for letter in LETTERS]
        assert all(math.isfinite(score) and score <= 0 for score in scores)
        assert row["prediction"] == LETTERS[max(range(4), key=scores.__getitem__)]
        p_best = float(np.logaddexp.reduce(scores))
        groups[variant][index] = row, p_best - scores[by_index[index]["target"]]
    assert groups.keys() == set(variants) and all(group.keys() == by_index.keys() for group in groups.values())

    for variant in variants:
        logits = np.load(ARTIFACT / f"logits-{variant}.npy")
        assert logits.shape == (2, 262144) and logits.dtype == np.float32 and np.isfinite(logits).all()
        subset = samples[:len(logits)]
        for row_logits, item in zip(logits, subset):
            scores = groups[variant][item["source_index"]][0]
            peak = float(np.max(row_logits))
            normalizer = peak + math.log(math.fsum(math.exp(float(value) - peak) for value in row_logits))
            for letter, token in zip(LETTERS, item["option_tokens"]):
                near(scores[f"logp_{letter}"], float(row_logits[token]) - normalizer)
    reference = groups["fp32"]
    seen = set()
    for agg in read_csv(HERE / "mmlu-summary.csv"):
        subset = [(index, row, loss) for index, (row, loss) in groups[agg["variant"]].items()
                  if agg["subject"] == "pooled" or row["subject"] == agg["subject"]]
        key = (agg["variant"], agg["subject"])
        assert key not in seen
        seen.add(key)
        correct = sum(row["target"] == row["prediction"] for _, row, _ in subset)
        flips = sum(row["prediction"] != reference[index][0]["prediction"] for index, row, _ in subset)
        assert (int(agg["questions"]), int(agg["correct"]), int(agg["prediction_flips_vs_fp32"])) == (
            len(subset), correct, flips)
        near(agg["choice_nll"], fmean(loss for _, _, loss in subset))
        near(agg["accuracy"], correct / len(subset))
    assert seen == {(variant, subject) for variant in variants for subject in (*SUBJECTS, "pooled")}

    outputs = [Path(__file__), HERE / "mmlu-results.csv", HERE / "mmlu-summary.csv",
               *ARTIFACT.glob("logits-*.npy")]
    report = {
        "status": "pass", "questions": len(samples), "variant_rows": len(samples) * len(task.VARIANTS),
        "framework_rows": len(samples), "aggregate_rows": len(seen),
        "sampled_option_logprobs_verified": len(variants) * 2 * len(LETTERS),
        "sha256": {str(path.relative_to(HERE)): digest(path) for path in outputs},
    }
    task.write_json(HERE / "mmlu-verification.json", report)
    print({key: value for key, value in report.items() if key != "sha256"})


if __name__ == "__main__":
    main()
