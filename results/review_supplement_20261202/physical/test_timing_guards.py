#!/usr/bin/env python3
"""Exercise the real OpenSTA boundary gate on small library-backed netlists."""
import hashlib
import json
import os
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUT = HERE.parent
rows = []
for kind, expected in (("legacy_virtual", 0), ("valid", 0), ("virtual", 1),
                       ("unconstrained", 1), ("no_reg_path", 1)):
    log = OUT / "logs" / f"physical-guard-v2-{kind}.txt"
    with log.open("x") as stream:
        process = subprocess.run(
            [str(ROOT.parent / "software/bin/openroad"), "-no_init", "-no_splash", "-exit",
             str(HERE / "test-timing-guards.tcl")], cwd=ROOT,
            env=dict(os.environ, DFPVU_GUARD_CASE=kind), stdout=stream,
            stderr=subprocess.STDOUT, timeout=30)
    rows.append({"case": kind, "exit_code": process.returncode, "expected_exit": expected,
                 "log": str(log.relative_to(OUT)),
                 "log_sha256": hashlib.sha256(log.read_bytes()).hexdigest()})
record = {"cases": rows, "scripts": {
    name: hashlib.sha256((HERE / name).read_bytes()).hexdigest()
    for name in ("test_timing_guards.py", "test-timing-guards.tcl", "timing-guards.tcl",
                 "timing-guard-fixture.v")}}
(HERE / "timing-guard-tests-v2.json").write_text(json.dumps(record, indent=2) + "\n")
print(json.dumps(record, indent=2))
assert all(row["exit_code"] == row["expected_exit"] for row in rows)
