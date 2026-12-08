#!/usr/bin/env python3
"""Run, bound and hash one routed timing experiment stage."""

import argparse
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from time import monotonic

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
WORKSPACE = ROOT.parent
PRIOR = ROOT / "results/review_followup_20261203"
TOOLS = WORKSPACE / "software"
OPENROAD = TOOLS / "bin/openroad"
PLATFORM = TOOLS / "openroad_src/test/Nangate45"
SCRIPT = OUT / "electrical-closure.tcl"


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def relative(path):
    return os.path.relpath(path, WORKSPACE)


def files_record(paths):
    return {relative(path): sha(path) for path in paths if path.is_file()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("repair", "route", "extract"))
    parser.add_argument("tag")
    parser.add_argument("odb", type=Path)
    parser.add_argument("--spef", type=Path)
    parser.add_argument("--cap-margin", type=float, default=2)
    parser.add_argument("--slew-margin", type=float, default=2)
    parser.add_argument("--route-iters", type=int, default=15)
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--record-existing", action="store_true",
                        help="Hash an already finished stage with an existing log and exit file")
    args = parser.parse_args()
    if re.fullmatch(r"[a-zA-Z0-9_-]+", args.tag) is None:
        parser.error("tag must be alphanumeric with optional '_' or '-'")
    if args.mode == "repair" and args.spef is None:
        parser.error("repair requires --spef")
    odb = args.odb.resolve(strict=True)
    spef = args.spef.resolve(strict=True) if args.spef is not None else None
    log = OUT / f"{args.tag}-{args.mode}.log"
    exit_file = log.with_suffix(".exit")
    manifest = log.with_suffix(".json")
    local = OUT / "local"
    local.mkdir(exist_ok=True)

    inputs = [odb, OPENROAD, SCRIPT, OUT / "run.py", ROOT / "openroad/nangate45/constraint.sdc",
              PRIOR / "physical/timing-guards.tcl", PLATFORM / "Nangate45_typ.lib",
              PLATFORM / "Nangate45.rc", PLATFORM / "Nangate45.rcx_rules"]
    if spef:
        inputs.append(spef)
    outputs = {
        "repair": [local / f"{args.tag}-grt.odb"],
        "route": [local / f"{args.tag}.odb", OUT / f"{args.tag}-drc.rpt"],
        "extract": [local / f"{args.tag}.spef"],
    }[args.mode]

    env = {
        "DFPVU_TIMING_MODE": args.mode,
        "DFPVU_TIMING_TAG": args.tag,
        "DFPVU_TIMING_INPUT_DB": relative(odb),
        "DFPVU_CAP_MARGIN": f"{args.cap_margin:g}",
        "DFPVU_SLEW_MARGIN": f"{args.slew_margin:g}",
        "DFPVU_ROUTE_ITERS": str(args.route_iters),
    }
    if spef:
        env["DFPVU_TIMING_INPUT_SPEF"] = relative(spef)
    command = ["/usr/bin/time", "-v", "timeout", "--kill-after=15s", f"{args.timeout}s",
               relative(OPENROAD), "-no_init", "-no_splash", "-exit", relative(SCRIPT)]
    if args.record_existing:
        elapsed = None
        result = int(exit_file.read_text())
    else:
        for path in (log, *outputs):
            if path.exists():
                parser.error(f"select a new tag to preserve {path.name}")
        input_hashes = files_record(inputs)
        start = monotonic()
        with log.open("wb") as stream:
            result = subprocess.run(command, cwd=WORKSPACE, env=os.environ | env,
                                    stdout=stream, stderr=subprocess.STDOUT).returncode
        elapsed = monotonic() - start
        exit_file.write_text(f"{result}\n")
    text = log.read_text()
    marker = f"DFPVU_STAGE_COMPLETE mode={args.mode} tag={args.tag}"
    record = {
        "cwd": str(WORKSPACE),
        "command": command,
        "environment": env,
        "exit_code": result,
        "elapsed_seconds": elapsed,
        "stage_completion_marker": marker in text,
        "inputs_sha256": files_record(inputs) if args.record_existing else input_hashes,
        "outputs_sha256": files_record([log, exit_file, *outputs]),
    }
    if args.record_existing:
        record["provenance_note"] = (
            "Initial run used this command without DFPVU_ROUTE_ITERS in the environment. "
            "This unused repair parameter is included for replay consistency."
        )
    manifest.write_text(json.dumps(record, indent=2) + "\n")
    print(f"{args.tag} {args.mode}: exit {result}, marker {marker in text}, {manifest.name}")
    if result != 0:
        raise SystemExit(result)
    if marker not in text or not all(path.exists() for path in outputs):
        raise SystemExit("OpenROAD exited without the expected completion marker and artifacts")


if __name__ == "__main__":
    main()
