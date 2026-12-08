#!/usr/bin/env python3
"""Reimplement the frozen full PvuTop with a corrected unsigned multiply width."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess


HERE = Path(__file__).resolve().parent
DFPVU = HERE.parents[2]
PRIOR = DFPVU / "results/review_followup_20261203"
LOCAL = HERE / "local/physical"
SOFTWARE = DFPVU.parent / "software"
YOSYS = DFPVU / "results/review_supplement_20261202/local/yosys-plugin-enabled/yosys"
LIBERTY = SOFTWARE / "openroad_src/test/Nangate45/Nangate45_typ.lib"
PLUGIN = HERE.parent / "area_power/local/slang-corrected/slang.so"
RTL = PRIOR / "local/division-sticky/vsrc/PvuTop.sv"


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(name, argv, env, timeout):
    log = HERE / (name + ".txt")
    with log.open("x") as stream:
        print(shlex.join(map(str, argv)), file=stream, flush=True)
        try:
            status = subprocess.run(argv, cwd=DFPVU, env=env, stdout=stream,
                                    stderr=subprocess.STDOUT, timeout=timeout).returncode
        except subprocess.TimeoutExpired:
            print("COMMAND_TIMEOUT", file=stream)
            status = 124
    print(name, status, flush=True)
    return {"status": status, "log": log.name, "log_sha256": sha(log)}


def product_widths(path):
    products = []
    cell = ""
    numbers = {}
    with path.open() as stream:
        for line in stream:
            if line.startswith("  cell $mul "):
                cell = line.split()[-1]
                numbers = {}
            if not cell:
                continue
            match = re.match(r"    parameter \\(A_SIGNED|B_SIGNED|A_WIDTH|B_WIDTH|Y_WIDTH) (\d+)", line)
            if match:
                numbers[match[1]] = int(match[2])
            zero = re.match(r"    connect \\(A|B) \{ (\d+)'0+ ", line)
            if zero:
                numbers[f"{zero[1]}_ZERO_EXTEND"] = int(zero[2])
            if line == "  end\n":
                width_a = numbers["A_WIDTH"] - numbers.get("A_ZERO_EXTEND", 0)
                width_b = numbers["B_WIDTH"] - numbers.get("B_ZERO_EXTEND", 0)
                if width_a == width_b == 28:
                    products.append({"cell": cell, **numbers})
                cell = ""
    return products


def verify_map():
    old = product_widths(PRIOR / "local/physical/coarse.il")
    new = product_widths(LOCAL / "coarse.il")
    assert len(old) == len(new) == 8 and all(r["Y_WIDTH"] == 55 for r in old), old
    assert all(r["Y_WIDTH"] == 56 for r in new), new
    (HERE / "product-widths.json").write_text(json.dumps({"old": old, "corrected": new}, indent=2) + "\n")
    assert (LOCAL / "PvuTop-mapped.json").is_file()
    return sha(LOCAL / "PvuTop-mapped.v")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("steps", nargs="+", choices=("map", "verify-map", "floorplan", "place", "cts", "grt"))
    args = parser.parse_args()
    LOCAL.mkdir(parents=True, exist_ok=True)
    physical = HERE / "physical"
    physical.mkdir(exist_ok=True)
    manifest_path = HERE / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.is_file() else {"steps": {}}
    hashed = [YOSYS, PLUGIN, LIBERTY, RTL, DFPVU / "openroad/nangate45/constraint.sdc"]
    inputs = {str(p): sha(p) for p in hashed}
    assert inputs[str(RTL)] == json.loads((PRIOR / "physical/manifest.json").read_text())["rtl_sha256"]
    assert not manifest.get("inputs") or manifest["inputs"] == inputs
    manifest["inputs"] = inputs
    for step in args.steps:
        env = dict(os.environ, PPA_CLOCK_PERIOD_NS="45", DFPVU_PHYSICAL_STAGE=step)
        if step == "map":
            text = (PRIOR / "physical/synth.ys").read_text()
            text = text.replace("results/review_followup_20261203/local/division-sticky/vsrc/PvuTop.sv", str(RTL))
            text = text.replace("results/review_followup_20261203/local/physical/", str(LOCAL) + "/")
            text = text.replace("results/review_followup_20261203/physical/", str(physical) + "/")
            script = physical / "synth.ys"
            script.write_text(text)
            record = run(step, [YOSYS, "-m", PLUGIN, "-Q", "-T", "-s", script], env, 600)
            if record["status"] == 0:
                record["netlist_sha256"] = verify_map()
        elif step == "verify-map":
            record = {"status": 0, "netlist_sha256": verify_map(),
                      "log": "map.txt", "log_sha256": sha(HERE / "map.txt")}
        else:
            source = PRIOR / "physical"
            (physical / "timing-guards.tcl").write_bytes((source / "timing-guards.tcl").read_bytes())
            script = physical / "implement.tcl"
            script.write_text((source / "implement.tcl").read_text().replace(
                "file join $output ../..", "file join $output ../../.."))
            record = run(step, [SOFTWARE / "bin/openroad", "-no_init", "-no_splash",
                                "-exit", script], env, 600)
            if record["status"] == 0:
                record["checkpoint_sha256"] = sha(LOCAL / f"{step}.odb")
        manifest["steps"][step] = record
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
        if record["status"]:
            raise SystemExit(record["status"])


if __name__ == "__main__":
    main()
