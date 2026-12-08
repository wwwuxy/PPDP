#!/usr/bin/env python3
"""Extract the installed FakeRAM macro's access-clock and leakage terms."""
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from build import ROOT, sha  # noqa: E402


def main():
    platform = ROOT / "software/openroad_src/test/Nangate45"
    name = "fakeram45_1024x32"
    library = platform / f"{name}.lib"
    lef = platform / f"{name}.lef"
    tool = ROOT / "software/bin/openroad"
    local = HERE / "local/sram"
    local.mkdir(parents=True, exist_ok=True)
    net = local / "sram.v"
    instances = []
    for word in range(4):
        bits = f"[{32*word+31}:{32*word}]"
        instances.append(f"  {name} macro{word} (.clk(clk), .we_in(we), .ce_in(ce), .addr_in(addr),\n"
                         f"      .wd_in(data{bits}), .w_mask_in(mask{bits}), .rd_out(q{bits}));\n")
    net.write_text("module sram(input clk, we, ce, input [9:0] addr,\n"
                   "  input [127:0] data, mask, output [127:0] q);\n"
                   + "".join(instances) + "endmodule\n")
    script = local / "power.tcl"
    script.write_text(f"""read_liberty {{{library}}}
read_lef {{{platform / 'Nangate45_tech.lef'}}}
read_lef {{{lef}}}
read_verilog {{{net}}}
link_design sram
create_clock -period 20 [get_ports clk]
set_power_activity -input -activity 0 -duty 0
report_power -digits 9 -format json
exit
""")
    log = HERE / "sram-power.log"
    with log.open("w") as stream:
        subprocess.run([tool, "-no_init", "-no_splash", "-exit", script], cwd=local,
                       stdout=stream, stderr=subprocess.STDOUT, timeout=90, check=True)
    out = log.read_text()
    macro = json.loads(out[out.rindex("\n{"):])["Total"]
    power_pj = macro["internal"] * 20_000
    text = library.read_text()
    entries = re.search(r"pin\(clk\)\s*\{(.*?)bus\(rd_out\)", text, re.S)[1]
    energies_fj = [float(a) for a in re.findall(r'values \("([\d.]+)"\)', entries)]
    assert len(energies_fj) == 2 and abs(power_pj - 4 * sum(energies_fj) / 1000) < 0.005
    latency = re.search(r"cell_rise\(scalar\)\s*\{\s*values \(\"([\d.]+)\"\)", text)[1]
    result = {"macro": name, "voltage": 1.1, "temperature_c": 25,
              "word_bits": 128, "banks_for_1_mib": 64, "clock_ns": 20,
              "macro_output_clk_to_q_ns": float(latency), "power_w_for_four_active_macros": macro,
              "clock_internal_pj_per_enabled_word": power_pj,
              "scope": "Four 32-bit test macros, no address/data switching; no decoder, mux, or clock gating overhead",
              "sha256": {str(p.relative_to(ROOT)): sha(p) for p in (library, lef, net, script, log)}}
    (HERE / "sram-power.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
