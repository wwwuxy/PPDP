#!/usr/bin/env python3
"""Measure Add/Mul endpoint cost with the same external ports and mapping recipe."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
PREVIOUS = ROOT / "results/review_supplement_20261202"
LIBERTY = ROOT.parent / "software/openroad_src/test/Nangate45/Nangate45_typ.lib"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def generate_wrapper(target):
    ports = [
        ("input", "", x) for x in ("clock", "reset", "io_in_valid", "io_out_ready", "mul")
    ] + [
        ("output", "", "io_in_ready"), ("output", "", "io_out_valid"),
        ("input", "[31:0]", "io_in_tag"), ("output", "[31:0]", "io_out_tag"),
        ("input", "[2:0]", "io_vector_size"), ("output", "[3:0]", "io_out_op"),
    ]
    for operand in ("io_posit_i1", "io_posit_i2", "io_posit_o"):
        direction = "output" if operand.endswith("_o") else "input"
        ports.extend((direction, "[31:0]", f"{operand}_{i}") for i in range(4))
    declarations = ",\n  ".join(" ".join(x for x in port if x) for port in ports)
    connections = [f".{name}({name})" for _, _, name in ports if name != "mul"]
    connections.append(".io_op(mul ? 4'd3 : 4'd1)")
    if target == "dfpvu":
        connections += [".io_Isposit(1'b1)", ".io_Outposit(1'b1)", ".io_float_mode(3'd3)",
                        ".io_float_posit(1'b0)", ".io_src_posit_width(6'd32)",
                        ".io_dst_posit_width(6'd32)", ".io_posit_i3(32'b0)"]
        connections.extend(f".io_float_{s}_{i}(64'b0)" for s in ("i", "i2") for i in range(4))
    return (f"module BenchAddMul(\n  {declarations}\n);\n"
            f"  {'PvuTop' if target == 'dfpvu' else 'FPnew32x4'} endpoint(\n    "
            + ",\n    ".join(connections) + "\n  );\nendmodule\n")


def main():
    target = sys.argv[1]
    assert target in ("dfpvu", "fpnew")
    attempt = sys.argv[2] if len(sys.argv) == 3 else target
    assert attempt in (target, f"{target}-retry")
    work = OUT / "local" / f"addmul-{attempt}"
    work.mkdir()
    report = OUT / "addmul"
    report.mkdir(exist_ok=True)
    wrapper = report / f"{attempt}-wrapper.sv"
    wrapper.write_text(generate_wrapper(target))
    flags = []
    if target == "dfpvu":
        sources = [OUT / "local/division-sticky/vsrc/PvuTop.sv"]
    else:
        manifest = json.loads((PREVIOUS / "cross_format_unit/manifest.json").read_text())
        command = manifest["build_fpnew"]["command"]
        sources = [Path(x) for x in command if x.endswith(".sv")]
        flags = [x for x in command if x.startswith("-I")]
    ys = report / f"{attempt}.ys"
    setup = ["read_slang --ignore-assertions --top BenchAddMul " + " ".join(
        [*flags, *map(str, sources), str(wrapper)]),
        "hierarchy -check -top BenchAddMul",
        "synth -top BenchAddMul -flatten -noabc -noshare -run begin:coarse",
        "opt -fast -full", "memory_map", "opt -full", "techmap", "opt_expr", "opt_clean",
        f"dfflibmap -liberty {LIBERTY}", f"read_liberty -lib {LIBERTY}",
        f"abc -fast -liberty {LIBERTY} -D 45000", "clean", "check -mapped -assert",
        f"tee -o {report / (attempt + '-stat.json')} stat -json -liberty {LIBERTY}",
        f"write_verilog -noattr -noexpr {work / 'BenchAddMul.v'}"]
    ys.write_text("\n".join(setup) + "\n")
    yosys = PREVIOUS / "local/yosys-plugin-enabled/yosys"
    slang = PREVIOUS / "local/yosys-slang/build/slang.so"
    argv = [str(yosys), "-m", str(slang), "-Q", "-T", "-s", str(ys)]
    log = report / f"{attempt}.txt"
    with log.open("x") as f:
        try:
            code = subprocess.run(argv, cwd=work, stdout=f, stderr=subprocess.STDOUT,
                                  timeout=600).returncode
        except subprocess.TimeoutExpired:
            code = 124
            f.write("\nCOMMAND_TIMEOUT\n")
    record = {"command": argv, "exit_code": code, "log_sha256": sha(log),
              "boundary": "four lanes plus existing control and adapter, Add/Mul only",
              "source_sha256": {str(p): sha(p) for p in
                               (*sources, wrapper, ys, yosys, slang, LIBERTY)}}
    (report / f"{attempt}-run.json").write_text(json.dumps(record, indent=2) + "\n")
    raise SystemExit(code)


if __name__ == "__main__":
    main()
