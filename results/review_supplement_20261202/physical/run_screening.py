#!/usr/bin/env python3
"""Preserve a CTS checkpoint before setup repair and screen signal routing."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUT = HERE.parent
WORK = OUT / "local/physical"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    manifest = {"policy": "CTS and signal routing screening; no setup repair or physical closure claim",
                "base_manifest_sha256": sha(HERE / "manifest.json"),
                "placed_input_sha256": sha(WORK / "place.odb"),
                "period_ns": 45, "timeout_seconds_per_stage": 900,
                "scripts": {name: sha(HERE / name) for name in
                            ("run_screening.py", "screening.tcl", "timing-guards.tcl")}}
    with (HERE / "screening-manifest.json").open("x") as stream:
        json.dump(manifest, stream, indent=2)
        stream.write("\n")
    rows = []
    for stage in ("cts", "grt", "route"):
        log = OUT / "logs" / f"physical-screened-{stage}.txt"
        command = [str(ROOT.parent / "software/bin/openroad"), "-no_init", "-no_splash", "-exit",
                   str(HERE / "screening.tcl")]
        started = time.time()
        with log.open("x") as stream:
            stream.write(json.dumps({"command": command, "stage": stage, "period_ns": 45}) + "\n")
            stream.flush()
            try:
                process = subprocess.run(command, cwd=ROOT,
                    env=dict(os.environ, PPA_CLOCK_PERIOD_NS="45", DFPVU_SCREEN_STAGE=stage),
                    stdout=stream, stderr=subprocess.STDOUT, timeout=900)
                code = process.returncode
            except subprocess.TimeoutExpired:
                stream.write("\nCOMMAND_TIMEOUT\n")
                code = 124
            except KeyboardInterrupt:
                stream.write("\nCOMMAND_INTERRUPTED\n")
                code = 130
        row = {"stage": stage, "exit_code": code, "elapsed_seconds": time.time() - started,
               "command": command, "log": str(log.relative_to(OUT)), "log_sha256": sha(log),
               "manifest_sha256": sha(HERE / "screening-manifest.json")}
        checkpoint = WORK / f"screened-{stage}.odb"
        if checkpoint.exists():
            row["checkpoint_sha256"] = sha(checkpoint)
        rows.append(row)
        (HERE / "screening-runs.json").write_text(json.dumps(rows, indent=2) + "\n")
        print(json.dumps(row), flush=True)
        if code:
            raise SystemExit(code)


if __name__ == "__main__":
    main()
