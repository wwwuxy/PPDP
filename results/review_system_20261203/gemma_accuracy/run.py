#!/usr/bin/env python3
"""Run the shared six-format intervention on the pinned local Gemma checkpoint."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import sys

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer, __version__ as transformers_version


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
WORKSPACE = ROOT.parent
PRIOR = ROOT / "results/review_followup_20261203/task_accuracy"
SUPPLEMENT = ROOT / "results/review_supplement_20261202"
MODEL = SUPPLEMENT / "local/models/gemma-3-1b-it"
REVISION = "dcc83ea841ab6100d6b47a070329e1ba4cf78752"
LOCAL = HERE / "local"
LIBRARY = PRIOR / "local/libtask_accuracy.so"
SCOPE = "down_proj"
MODULE = "mlp.down_proj"

sys.path.insert(0, str(PRIOR))
import run_task_accuracy as task


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


@torch.inference_mode()
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--threads", type=int, choices=range(1, 9), default=6)
    args = parser.parse_args()
    batch_size = 2
    LOCAL.mkdir(exist_ok=True)
    task.HERE, task.LOCAL = HERE, LOCAL
    torch.set_num_threads(args.threads)
    torch.set_num_interop_threads(1)
    torch.set_default_dtype(torch.float32)
    torch.manual_seed(task.SEED)

    source_manifest = SUPPLEMENT / "model-sources.json"
    source = next(row for row in json.loads(source_manifest.read_text()) if row["repository"] == "google/gemma-3-1b-it")
    assert source["revision"] == REVISION and source["status"] == "verified"
    task_manifest = json.loads((PRIOR / "run-manifest.json").read_text())
    assert digest(LIBRARY) == task_manifest["sha256"][str(LIBRARY.relative_to(WORKSPACE))]

    tokenizer = AutoTokenizer.from_pretrained(MODEL, local_files_only=True)
    windows = task.load_windows(tokenizer)
    model = AutoModelForCausalLM.from_pretrained(MODEL, local_files_only=True, dtype=torch.float32,
                                                 attn_implementation="sdpa").eval()
    assert all(parameter.dtype == torch.float32 and parameter.device.type == "cpu"
               for parameter in model.parameters())
    modules = {MODULE: model.model.layers[0].get_submodule(MODULE)}
    assert tuple(modules[MODULE].weight.shape) == (1152, 6912) and modules[MODULE].bias is None
    scales = task.scales(model, modules, windows, batch_size)
    files = [*sorted(path for path in MODEL.iterdir() if path.is_file()), source_manifest,
             Path(__file__), HERE / "protocol.md", PRIOR / "run_task_accuracy.py",
             PRIOR / "task_kernel.cpp", LIBRARY, HERE / "windows.json", HERE / "calibration.json",
             SUPPLEMENT / "accuracy/run_accuracy.py", SUPPLEMENT / "reference/reference-validation.json"]
    task.write_json(HERE / "run-manifest.json", {
        "repository": source["repository"], "revision": REVISION, "scope": SCOPE, "module": MODULE,
        "dtype": "torch.float32", "device": "cpu", "attention": "sdpa",
        "threads": args.threads, "batch_size": batch_size, "vocab_size": model.config.vocab_size,
        "torch": torch.__version__, "transformers": transformers_version,
        "python": sys.version, "platform": platform.platform(),
        "command": [sys.executable, *sys.orig_argv[1:]],
        "sha256": {str(path.relative_to(WORKSPACE)): digest(path) for path in files},
    })

    reference = task.evaluate(model, windows, "framework", "fp32", batch_size)
    task.write_csv(HERE / "framework-tokens.csv", reference)
    kernel = task.Kernel(LIBRARY, args.threads)
    rows, all_counts = [], {}
    for variant in task.VARIANTS:
        with task.replace_linears(kernel, modules, scales, variant, SCOPE) as counts:
            rows.extend(task.evaluate(model, windows, SCOPE, variant, batch_size))
        assert counts[MODULE]["calls"] == 16 // batch_size
        all_counts[variant] = counts
    summaries, window_rows = task.aggregate(rows, SCOPE)
    task.write_csv(HERE / f"{SCOPE}-tokens.csv", rows)
    task.write_csv(HERE / f"{SCOPE}-summary.csv", summaries)
    task.write_csv(HERE / f"{SCOPE}-windows.csv", window_rows)
    task.write_json(HERE / f"{SCOPE}-projection-counts.json", all_counts)
    comparison = task.metrics(reference, {
        (r["corpus"], r["window"], r["position"]): r for r in rows if r["variant"] == "fp32"
    }, SCOPE, "framework_fp32", "pooled")
    task.write_csv(HERE / f"{SCOPE}-framework-control.csv", [comparison])
    print(f"{SCOPE} complete with {len(rows)} token-format rows", flush=True)


if __name__ == "__main__":
    main()
