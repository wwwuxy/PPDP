#!/usr/bin/env python3
"""Replay full per-projection K using the existing MAC driver's K=0 CLI."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
spec = importlib.util.spec_from_file_location("review_runner", ROOT / "tools/run_review_correctness.py")
runner = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = runner
spec.loader.exec_module(runner)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    rows = []
    for profile in ("qwen3-0.6b", "gemma3-1b", "phi4-mini"):
        phase = f"{profile}-fp32-input"
        base = json.loads((OUT / f"{phase}-runs.json").read_text())[-1]
        assert base["case"].startswith("trace_long_K") and base["exit_code"] == 0
        binary = OUT / "local" / phase / "obj_dir/VPvuTop"
        assert sha(binary) == base["binary_sha256"]
        assert sha(OUT / base["reference_manifest"]) == base["reference_manifest_sha256"]
        for cohort in ("auto-bf16", "explicit-fp32"):
            trace = (OUT / "local/traces" / f"{profile}-auto" if cohort == "auto-bf16"
                     else OUT / "accuracy/local/trace-float32" / profile)
            identity = runner.trace_identity(trace, profile, "direct")
            manifest = OUT / f"full-linear-k-{profile}-{cohort}-inputs.json"
            with manifest.open("x") as stream:
                json.dump(identity, stream, indent=2)
                stream.write("\n")
            command = [str(binary), str(trace), "4", "4", "0"]
            log = OUT / "logs" / f"full-linear-k-{profile}-{cohort}.txt"
            started = time.time()
            with log.open("x") as stream:
                stream.write(json.dumps({"command": command, "scope": "all-decoder-linear-full-K",
                    "K_policy": "existing CLI K=0 means each module's entire input width"}) + "\n")
                stream.flush()
                try:
                    result = subprocess.run(command, cwd=ROOT, stdout=stream,
                                            stderr=subprocess.STDOUT, timeout=300)
                    code = result.returncode
                except subprocess.TimeoutExpired:
                    stream.write("\nCOMMAND_TIMEOUT\n")
                    code = 124
            modules = identity["metadata"]["modules"]
            row = {"profile": profile, "cohort": cohort, "exit_code": code,
                   "module_K": {module["name"]: module["input_shape"][1] for module in modules},
                   "outputs": len(modules) * 16, "elapsed_seconds": time.time() - started,
                   "command": command, "log": str(log.relative_to(OUT)), "log_sha256": sha(log),
                   "input_manifest": manifest.name, "input_manifest_sha256": sha(manifest),
                   "binary_sha256": base["binary_sha256"], "rtl_sha256": base["rtl_sha256"],
                   "base_run_index": f"{phase}-runs.json",
                   "reference_manifest": base["reference_manifest"],
                   "reference_manifest_sha256": base["reference_manifest_sha256"]}
            rows.append(row)
            (OUT / "full-linear-k-runs.json").write_text(json.dumps(rows, indent=2) + "\n")
            print(json.dumps(row), flush=True)
            if code:
                raise SystemExit(code)


if __name__ == "__main__":
    main()
