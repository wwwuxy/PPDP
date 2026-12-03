#!/usr/bin/env python3
"""Map one exact division core boundary and measure its combinational path."""
import argparse
import hashlib
import json
from pathlib import Path
import os
import re
import subprocess

HERE = Path(__file__).resolve().parent
OUT = HERE.parent
ROOT = OUT.parents[1]
PINNED = ROOT / "results/review_supplement_20261202/local"
PLATFORM = ROOT.parent / "software/openroad_src/test/Nangate45"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("name", choices=("original", "radix4", "radix4-sticky"))
    parser.add_argument("rtl", type=Path)
    args = parser.parse_args()
    rtl = args.rtl.resolve()
    work = OUT / "local" / f"map-{args.name}"
    work.mkdir()
    yosys = PINNED / "yosys-plugin-enabled/yosys"
    plugin = PINNED / "yosys-slang/build/slang.so"
    lib = PLATFORM / "Nangate45_typ.lib"
    openroad = ROOT.parent / "software/bin/openroad"
    netlist = work / "Div-mapped.v"
    ys = work / "synth.ys"
    ys.write_text(f"""read_slang --top Div {rtl}
hierarchy -check -top Div
synth -top Div -flatten -noabc -noshare -run begin:coarse
opt -fast -full
memory_map
opt -full
techmap
opt_expr
opt_clean
read_liberty -lib {lib}
abc -fast -liberty {lib} -D 45000
clean
hierarchy -check -top Div
check -mapped -assert
stat -liberty {lib}
write_verilog -noattr -noexpr {netlist}
""")
    sta = work / "delay.tcl"
    sta.write_text(f"""read_liberty {lib}
read_lef {PLATFORM / 'Nangate45_tech.lef'}
read_lef {PLATFORM / 'Nangate45_stdcell.lef'}
read_verilog {netlist}
link_design Div
set_max_delay 200 -from [all_inputs] -to [all_outputs]
report_checks -path_delay max -format full -digits 6
exit
""")
    rows = {"experiment": args.name, "boundary": "four-lane combinational Div module",
            "parasitics": "cell delay only", "mapping_target_ps":45000,
            "source_sha256": {str(path): sha(path) for path in
                             (rtl, yosys, plugin, lib, openroad, ys, sta)}}
    commands = [[str(yosys), "-m", str(plugin), "-Q", "-T", "-s", str(ys)],
                [str(openroad), "-no_init", "-no_splash", "-exit", str(sta)]]
    for name, command in zip(("mapping", "delay"), commands):
        log = HERE / f"{args.name}-{name}.txt"
        with log.open("x") as f:
            f.write(json.dumps(command) + "\n")
            f.flush()
            try:
                result = subprocess.run(command, cwd=work, stdout=f, stderr=subprocess.STDOUT,
                                        timeout=600, env=os.environ.copy())
                code = result.returncode
            except subprocess.TimeoutExpired:
                f.write("\nCOMMAND_TIMEOUT\n")
                code = 124
        rows[name] = {"command": command, "exit_code": code, "log": log.name, "sha256": sha(log)}
        if code:
            break
    if rows.get("delay", {}).get("exit_code") == 0:
        delay_report = (HERE / f"{args.name}-delay.txt").read_text()
        arrivals = re.findall(r"^\s*([\d.]+)\s+data arrival time", delay_report, flags=re.M)
        assert len(arrivals) == 1, arrivals
        rows["combinational_cell_delay_ns"] = float(arrivals[0])
        area_report = (HERE / f"{args.name}-mapping.txt").read_text()
        rows["cell_area_um2"] = float(re.findall(r"Chip area.*?:\s+([\d.]+)", area_report)[-1])
        rows["netlist_sha256"] = sha(netlist)
    (HERE / f"{args.name}-map.json").write_text(json.dumps(rows, indent=2) + "\n")
    print(json.dumps(rows, indent=2))
    if code:
        raise SystemExit(code)


if __name__ == "__main__":
    main()
