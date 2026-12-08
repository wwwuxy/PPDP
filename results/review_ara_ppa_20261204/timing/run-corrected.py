#!/usr/bin/env python3
"""Run bounded physical checks from the corrected full PvuTop GRT checkpoint."""

import argparse
import json
import os
import subprocess
from pathlib import Path
from time import monotonic

from run import OPENROAD, OUT, PLATFORM, PRIOR, ROOT, WORKSPACE, files_record, relative, sha

CORRECTED = OUT.parent / "full_core"
DEFAULT_GRT = CORRECTED / "local/physical/grt.odb"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("grt-sweep", "route"))
    parser.add_argument("--odb", type=Path, default=DEFAULT_GRT)
    parser.add_argument("--timeout", type=int, default=660)
    parser.add_argument("--route-iters", type=int, default=1)
    args = parser.parse_args()
    odb = args.odb.resolve(strict=True)
    if odb == DEFAULT_GRT:
        grt_step = json.loads((CORRECTED / "manifest.json").read_text())["steps"]["grt"]
        if grt_step["status"] != 0 or sha(odb) != grt_step["checkpoint_sha256"]:
            parser.error("corrected GRT manifest does not verify the checkpoint")
    stage = f"corrected-{args.mode}"
    script = OUT / f"{stage}.tcl"
    log = OUT / f"{stage}.log"
    exit_file = log.with_suffix(".exit")
    manifest = log.with_suffix(".json")
    outputs = [log, exit_file]
    if args.mode == "route":
        outputs.extend([OUT / "local/corrected.odb", OUT / "local/corrected-drc.rpt"])
    if any(path.exists() for path in outputs):
        parser.error(f"{stage} artifacts already exist")

    command = ["/usr/bin/time", "-v", "timeout", "--kill-after=15s", f"{args.timeout}s",
               relative(OPENROAD), "-no_init", "-no_splash", "-exit", relative(script)]
    env = {"DFPVU_CORRECTED_GRT_DB": relative(odb),
           "DFPVU_CORRECTED_ROUTE_ITERS": str(args.route_iters)}
    inputs = files_record([odb, OPENROAD, script, Path(__file__).resolve(),
                           ROOT / "openroad/nangate45/constraint.sdc",
                           PRIOR / "physical/timing-guards.tcl", PLATFORM / "Nangate45_typ.lib",
                           PLATFORM / "Nangate45.rc", CORRECTED / "local/physical/PvuTop-mapped.v"])
    start = monotonic()
    with log.open("wb") as stream:
        result = subprocess.run(command, cwd=WORKSPACE, env=os.environ | env,
                                stdout=stream, stderr=subprocess.STDOUT).returncode
    elapsed = monotonic() - start
    exit_file.write_text(f"{result}\n")
    marker = f"DFPVU_STAGE_COMPLETE mode={args.mode} tag=corrected"
    stage_complete = marker in log.read_text()
    manifest.write_text(json.dumps({
        "command": command,
        "cwd": str(WORKSPACE),
        "environment": env,
        "elapsed_seconds": elapsed,
        "exit_code": result,
        "stage_completion_marker": stage_complete,
        "inputs_sha256": inputs,
        "outputs_sha256": files_record(outputs),
    }, indent=2) + "\n")
    print(f"{stage}: exit {result}, marker {stage_complete}, {manifest.name}")
    if result != 0:
        raise SystemExit(result)
    if not stage_complete or not all(path.exists() for path in outputs):
        raise SystemExit("OpenROAD exited without the expected completion marker and artifacts")


if __name__ == "__main__":
    main()
