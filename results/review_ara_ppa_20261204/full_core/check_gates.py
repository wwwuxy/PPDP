#!/usr/bin/env python3
"""Replay high-product-bit Posit32 operations on old and corrected mapped gates."""
import argparse
import json
import subprocess
import sys

from implement import HERE, LOCAL, PRIOR, sha


sys.path.insert(0, str(HERE.parent / "area_power"))
from activity import circuit_description  # noqa: E402


def main(labels, tag):
    assert "/" not in tag
    helper = HERE.parent / "area_power" / "simulate.cpp"
    text = helper.read_text()
    narrow = "void drive(const std::string &port, uint32_t value)"
    assert text.count(narrow) == 1
    LOCAL.mkdir(parents=True, exist_ok=True)
    (LOCAL / "gate_engine.cpp").write_text(text.replace(narrow, narrow.replace("uint32", "uint64")))
    binary = LOCAL / "check_gates"
    subprocess.run(["g++", "-std=c++17", "-O3", "-I", str(LOCAL),
                    str(HERE / "check_gates.cpp"), "-o", str(binary)], check=True)
    for label in labels:
        netlist = (PRIOR / "local/physical" if label == "legacy" else LOCAL) / "PvuTop-mapped.json"
        circuit = LOCAL / f"{label}-logic.txt"
        module = json.loads(netlist.read_text())["modules"]["PvuTop"]
        circuit_description(module, circuit)
        stem = f"gate-{label}" + (f"-{tag}" if tag else "")
        log = HERE / f"{stem}.txt"
        with log.open("x") as output:
            code = subprocess.run([binary, circuit], stdout=output, stderr=subprocess.STDOUT,
                                  timeout=90).returncode
        print(label, code, flush=True)
        (HERE / f"{stem}.json").write_text(json.dumps(
            {"exit_code": code, "log_sha256": sha(log), "mapped_json_sha256": sha(netlist),
             "gate_engine_sha256": sha(helper), "test_sha256": sha(HERE / "check_gates.cpp")}, indent=2) + "\n")
        assert code == (1 if label == "legacy" else 0), log


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels", nargs="+", choices=("legacy", "corrected"))
    parser.add_argument("--tag", default="")
    args = parser.parse_args()
    main(args.labels, args.tag)
