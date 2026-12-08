#!/usr/bin/env python3
"""Compare five first-layer formats on aligned GPT-2 and Qwen3 holdout windows."""
import csv
import hashlib
import json
import math
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
PACKED = HERE.parents[1]
FORMATS = ("fp32", "p16", "fp16", "bf16", "int8pow2")
SEED = 20261206
DRAWS = 100_000
LENGTH = 128
PPL_MARGIN_PERCENT = 0.5
ACCURACY_MARGIN_PP = -1.0


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_scores(directory, arm, positions):
    path = directory / f"{arm}-tokens.csv"
    with path.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert [(int(r["window"]), int(r["position"])) for r in rows] == positions
    array = np.array([(int(r["target"]), int(r["prediction"]), float(r["negative_log_likelihood"]))
                      for r in rows])
    assert np.isfinite(array).all()
    return array[:, 0], array[:, 1], array[:, 2], sha(path)


def compare_model(model, window_count, projections):
    directory = PACKED / f"task-{model}-fcs-match"
    manifest = json.loads((directory / "manifest.json").read_text())
    previous = json.loads((PACKED / f"task-{model}-matched-holdout/manifest.json").read_text())
    summary_path = directory / "summary.json"
    old_quality = PACKED.parent / f"review_p16_precision_20261204/{model}/windows.json"
    assert manifest["window_manifest_sha256"] == previous["window_manifest_sha256"] == sha(old_quality)
    assert all(manifest[key] == previous[key] for key in
               ("checkpoint_sha256", "reference_library_sha256", "modules", "indices", "excluded_indices"))
    assert manifest["length"] == LENGTH and len(manifest["indices"]) == window_count
    assert len(manifest["modules"]) == projections
    assert manifest["summary_sha256"] == sha(summary_path)
    records = {r["variant"]: r for r in json.loads(summary_path.read_text())}
    assert set(records) == set(FORMATS)
    windows = json.loads(old_quality.read_text())["windows"]
    expected_targets = [gold for i in manifest["indices"] for gold in windows[i]["tokens"][1:LENGTH]]
    positions = [(i, j) for i in manifest["indices"] for j in range(LENGTH - 1)]
    target_ref, prediction_ref, nll_ref, _ = read_scores(directory, "fp32", positions)
    assert target_ref.tolist() == expected_targets
    correct_ref = prediction_ref == target_ref
    paired_samples = np.random.default_rng(SEED).integers(window_count, size=(DRAWS, window_count))
    results = []
    for arm in FORMATS:
        target, prediction, nll, digest = read_scores(directory, arm, positions)
        assert np.array_equal(target, target_ref)
        correct = prediction == target
        recorded = records[arm]
        assert recorded["labels"] == len(positions) and recorded["correct"] == int(correct.sum())
        assert set(recorded["linear_calls_tokens"]) == set(manifest["modules"])
        assert set(recorded["linear_calls_tokens"].values()) == {window_count * LENGTH}
        score = math.exp(nll.mean())
        assert math.isclose(score, recorded["ppl"], rel_tol=1e-12)
        nll_delta = (nll - nll_ref).reshape(window_count, LENGTH - 1).mean(axis=1)
        accuracy_delta = (correct.astype(int) - correct_ref.astype(int)).reshape(window_count, LENGTH - 1).mean(axis=1)
        upper_ppl = 100 * np.expm1(np.quantile(nll_delta[paired_samples].mean(axis=1), 0.975))
        lower_accuracy = 100 * np.quantile(accuracy_delta[paired_samples].mean(axis=1), 0.025)
        results.append(dict(arm=arm, perplexity=score, correct=int(correct.sum()),
                            top1_disagreements=int(np.count_nonzero(prediction != prediction_ref)),
                            delta_ppl_percent=100 * math.expm1(nll_delta.mean()),
                            upper_ppl_percent=float(upper_ppl),
                            delta_accuracy_pp=float(100 * accuracy_delta.mean()),
                            lower_accuracy_pp=float(lower_accuracy),
                            passed=bool(upper_ppl <= PPL_MARGIN_PERCENT
                                        and lower_accuracy >= ACCURACY_MARGIN_PP),
                            token_sha256=digest))
    return dict(model=model, windows=manifest["indices"], predictions=len(positions),
                linears=manifest["modules"],
                manifest=str((directory / "manifest.json").relative_to(PACKED)),
                manifest_sha256=sha(directory / "manifest.json"), results=results)


def main():
    result = dict(reference="ordered FP32 first-layer projections", tokens_per_window=LENGTH,
                  seed=SEED, bootstrap_draws=DRAWS, ppl_margin_percent=PPL_MARGIN_PERCENT,
                  accuracy_margin_pp=ACCURACY_MARGIN_PP,
                  models=[compare_model("gpt2", 16, 4), compare_model("qwen3", 8, 7)])
    output = HERE / "quality-matched.json"
    output.write_text(json.dumps(result, indent=2) + "\n")
    for model in result["models"]:
        for row in model["results"]:
            print(model["model"], row["arm"], f"PPL {row['perplexity']:.5f}",
                  f"upper {row['upper_ppl_percent']:+.3f}%",
                  f"lower {row['lower_accuracy_pp']:+.3f} pp", "pass" if row["passed"] else "outside")


if __name__ == "__main__":
    main()
