#!/usr/bin/env python3
"""Replay the matched-input programs on a successfully built Ara testbench."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys


HERE = Path(__file__).resolve().parent
SHA = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    executable = Path(sys.argv[1]).resolve()
    implementation = executable.parent.name
    binary_sha = SHA(executable)
    builds = json.loads((HERE / "elf-manifest.json").read_text())["software_builds"]
    rows = []
    for build in builds:
        name = f"{build['dtype']}-{build['variant']}"
        elf = HERE / "local" / f"{name}.elf"
        assert SHA(elf) == build["elf_sha256"]
        argv = [str(executable), "-c", "3000000", "-l", f"ram,{elf},elf"]
        log = HERE / f"{implementation}-{name}-rtl.txt"
        with log.open("x") as stream:
            try:
                code = subprocess.run(argv, stdout=stream, stderr=subprocess.STDOUT,
                                      cwd=HERE / "local", env=os.environ.copy(),
                                      timeout=180).returncode
            except subprocess.TimeoutExpired:
                code = 124
                stream.write("\nCOMMAND_TIMEOUT\n")
        line = re.search(
            r"RESULT cycles=(\d+) vl=(\d+) vlen_bytes=(\d+) mismatches=(\d+) checksum=(\d+)",
            log.read_text())
        metrics = dict(zip(("cycles", "vl", "vlen_bytes", "mismatches", "checksum"),
                           map(int, line.groups()))) if line else None
        verified = bool(code == 0 and metrics and metrics["cycles"] > 0 and
                        metrics["vlen_bytes"] == 512 and metrics["vl"] == build["avl"] and
                        metrics["mismatches"] == 0 and metrics["checksum"] == build["expected_checksum"])
        rows.append({"name": name, "verified": verified, "metrics": metrics,
                     "command": argv, "exit_code": code, "elf_sha256": SHA(elf),
                     "binary_sha256": binary_sha, "log_sha256": SHA(log), "log": log.name})
        (HERE / f"{implementation}-rtl-results.json").write_text(json.dumps(rows, indent=2) + "\n")
        print(name, "verified" if verified else "failed", metrics, flush=True)
    if not all(row["verified"] for row in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
