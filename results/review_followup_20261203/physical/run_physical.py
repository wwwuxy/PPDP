#!/usr/bin/env python3
"""Run stage-separated diagnostic implementation with per-command time limits."""
import argparse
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
OPENROAD = ROOT.parent / "software/bin/openroad"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stages", nargs="+", default=["floorplan", "place", "cts", "grt", "route"],
                        choices=["floorplan", "place", "cts", "grt", "route"])
    parser.add_argument("--timeout", type=int, default=900)
    args = parser.parse_args()
    netlist = WORK / "PvuTop-mapped.v"
    if not netlist.is_file():
        parser.error("mapped netlist missing; run and verify synth-fast.ys first")
    manifest = {"boundary": "whole PvuTop; includes exchange/control/division; not native FP32 baseline",
                "stage_qualification": "fast mapping; typical library; no signoff or energy claim",
                "netlist_sha256": sha(netlist), "rtl_sha256": sha(OUT / "local/division-sticky/vsrc/PvuTop.sv"),
                "openroad_sha256": sha(OPENROAD), "sdc_sha256": sha(ROOT / "openroad/nangate45/constraint.sdc"),
                "scripts": {p.name: sha(p) for p in HERE.glob("*.tcl")},
                "library": {}}
    library_root = ROOT.parent / "software/openroad_src/test/Nangate45"
    for name in ("Nangate45_typ.lib", "Nangate45_tech.lef", "Nangate45_stdcell.lef", "Nangate45.rc", "Nangate45.tracks"):
        manifest["library"][name] = sha(library_root / name)
    manifest_file = HERE / "manifest.json"
    if manifest_file.exists() and json.loads(manifest_file.read_text()) != manifest:
        parser.error("physical inputs changed; preserve these results and use a new experiment directory")
    manifest_file.write_text(json.dumps(manifest, indent=2) + "\n")
    records_file = HERE / "runs.json"
    records = json.loads(records_file.read_text()) if records_file.exists() else []
    env = dict(os.environ, PPA_CLOCK_PERIOD_NS="45")
    jobs = [("sweep-mapped", "mapped", HERE / "sta-sweep.tcl")]
    for stage in args.stages:
        jobs.append((stage, stage, HERE / "implement.tcl"))
        if stage in ("place", "cts", "grt"):
            jobs.append((f"sweep-{stage}", stage, HERE / "sta-sweep.tcl"))
    for name, stage, script in jobs:
        if any(row["job"] == name for row in records):
            # Failed jobs remain visible; reruns require a new experiment index.
            old = next(row for row in records if row["job"] == name)
            if old["exit_code"] != 0:
                raise SystemExit(f"previous {name} failed; preserve failure and use a new run index")
            continue
        log = OUT / "logs" / f"physical-{name}.txt"
        command = [str(OPENROAD), "-no_init", "-no_splash", "-exit", str(script)]
        started = time.time()
        # An interrupted job can leave a log before runs.json is updated.
        # Preserve it and require an explicitly new attempt directory.
        with log.open("x") as stream:
            stream.write(json.dumps({"command": command, "stage": stage, "period_ns": 45}) + "\n")
            stream.flush()
            try:
                result = subprocess.run(command, cwd=ROOT, env=dict(env, DFPVU_PHYSICAL_STAGE=stage),
                                        stdout=stream, stderr=subprocess.STDOUT, timeout=args.timeout)
                code = result.returncode
            except subprocess.TimeoutExpired:
                stream.write("\nCOMMAND_TIMEOUT\n")
                code = 124
            except KeyboardInterrupt:
                stream.write("\nCOMMAND_INTERRUPTED\n")
                code = 130
        row = {"job": name, "stage": stage, "exit_code": code,
               "started_epoch": started, "elapsed_seconds": time.time() - started,
               "log": str(log.relative_to(OUT)), "log_sha256": sha(log),
               "manifest_sha256": sha(manifest_file)}
        checkpoint = WORK / f"{stage}.odb"
        if checkpoint.exists():
            row["checkpoint_sha256"] = sha(checkpoint)
        records.append(row)
        records_file.write_text(json.dumps(records, indent=2) + "\n")
        print(json.dumps(row), flush=True)
        if code != 0:
            raise SystemExit(code)


if __name__ == "__main__":
    main()
