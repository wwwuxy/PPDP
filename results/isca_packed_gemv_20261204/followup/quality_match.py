#!/usr/bin/env python3
"""Check the predeclared quality margins on paired, disjoint windows."""
import csv
import json
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent


def compare(model):
    directory = HERE.parent / f"task-{model}-matched-holdout"
    manifest = json.loads((directory / "manifest.json").read_text())
    assert manifest["length"] == 64
    assert not (set(manifest["indices"]) & set(manifest["excluded_indices"]))
    assert len(manifest["indices"]) == (8 if model == "qwen3" else 16)

    def read(arm):
        with (directory / f"{arm}-tokens.csv").open() as stream:
            return list(csv.DictReader(stream))

    baseline, candidate = read("p16"), read("int8pow2")
    positions = [(str(index), str(pos)) for index in manifest["indices"] for pos in range(63)]
    assert [(row["window"], row["position"]) for row in baseline] == positions
    assert [(row["window"], row["position"]) for row in candidate] == positions
    nll, accuracy = [], []
    for arm, ref in zip(candidate, baseline, strict=True):
        assert arm["target"] == ref["target"]
        nll.append(float(arm["negative_log_likelihood"]) - float(ref["negative_log_likelihood"]))
        accuracy.append(int(arm["prediction"] == arm["target"]) - int(ref["prediction"] == ref["target"]))
    differences = np.array([nll, accuracy]).reshape(2, -1, 63).mean(axis=-1)
    windows = differences.shape[1]
    draws = np.random.default_rng(20261205).integers(windows, size=(100000, windows))
    boot = differences[:, draws].mean(axis=-1)
    ppl_upper = 100 * np.expm1(np.quantile(boot[0], 0.975))
    accuracy_lower = 100 * np.quantile(boot[1], 0.025)
    return dict(model=model, windows=windows, positions=len(positions),
                delta_ppl_percent=float(100 * np.expm1(differences[0].mean())),
                delta_accuracy_pp=float(100 * differences[1].mean()),
                top1_changes=sum(a["prediction"] != b["prediction"] for a, b in zip(candidate, baseline)),
                upper_ppl_percent=float(ppl_upper), lower_accuracy_pp=float(accuracy_lower),
                passed=bool(ppl_upper <= 0.5 and accuracy_lower >= -1.0))


if __name__ == "__main__":
    print(json.dumps([compare(model) for model in ("qwen3", "gpt2")], indent=2))
