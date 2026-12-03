#!/usr/bin/env python3
"""Retry the local detailed_route interface without replacing failed evidence."""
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


manifest = {"input_checkpoint_sha256": sha(WORK / "grt.odb"),
            "parent_manifest_sha256": sha(HERE / "manifest.json"),
            "scripts": {name: sha(HERE / name) for name in ("route-empty-pg.tcl", "run_route_empty_pg.py")},
            "reason": "mark only verified-empty PG placeholders special; connected signal nets unchanged",
            "scope": "signal routing diagnostic; no setup repair, extracted RC, or signoff claim"}
with (HERE / "route-empty-pg-manifest.json").open("x") as stream:
    json.dump(manifest, stream, indent=2)
    stream.write("\n")
command = [str(ROOT.parent / "software/bin/openroad"), "-no_init", "-no_splash", "-exit",
           str(HERE / "route-empty-pg.tcl")]
log = OUT / "logs/physical-route-empty-pg.txt"
started = time.time()
with log.open("x") as stream:
    try:
        result = subprocess.run(command, cwd=ROOT, env=dict(os.environ, PPA_CLOCK_PERIOD_NS="45"),
                                stdout=stream, stderr=subprocess.STDOUT, timeout=900)
        code = result.returncode
    except subprocess.TimeoutExpired:
        stream.write("\nCOMMAND_TIMEOUT\n")
        code = 124
    except KeyboardInterrupt:
        stream.write("\nCOMMAND_INTERRUPTED\n")
        code = 130
record = {"command": command, "exit_code": code, "elapsed_seconds": time.time() - started,
          "log": str(log.relative_to(OUT)), "log_sha256": sha(log),
          "manifest_sha256": sha(HERE / "route-empty-pg-manifest.json")}
for name in ("route-empty-pg.odb",):
    if (WORK / name).exists():
        record[name + "_sha256"] = sha(WORK / name)
(HERE / "route-empty-pg-run.json").write_text(json.dumps(record, indent=2) + "\n")
print(json.dumps(record, indent=2))
raise SystemExit(code)
