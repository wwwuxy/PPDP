#!/usr/bin/env python3
"""Build and measure shared-memory GEMV with the frozen Ara Verilator shell."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PRIOR = HERE.parent / "review_followup_20261203/ara_kernel"
ARA = HERE.parent / "review_supplement_20261202/local/ara"
BASE = PRIOR / "local/small-memory-sram"
LOCAL = HERE / "local"
LOGS = HERE / "logs"
sys.path.insert(0, str(PRIOR))
import generate_inputs as fixtures  # noqa: E402

SHAPES = {'main': (128, 256), 'small': (32, 128), 'long': (128, 1024)}


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(argv, logfile, cwd, timeout, env=None):
    with logfile.open("x") as log:
        print(shlex.join(map(str, argv)), file=log, flush=True)
        try:
            return subprocess.run(argv, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                                  timeout=timeout, env=env).returncode
        except subprocess.TimeoutExpired:
            print("COMMAND_TIMEOUT", file=log)
            return 124


def replace_once(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new)


def prepare_program(rows, reduction):
    text = (PRIOR / "gemv.c").read_text()
    text = replace_once(text, 'Rows = 128, Reduction = 256', f'Rows = {rows}, Reduction = {reduction}')
    text = '#include "mmio_gemv.h"\n' + text
    text = text.replace('#if VL_CAP != 0', '#if VL_CAP != 0 && !DFPVU')
    text = replace_once(text, 'int main(void) {\n#if VL_CAP == 0',
                        'int main(void) {\n#if DFPVU\n    size_t vl = 4;\n#elif VL_CAP == 0')
    text = replace_once(text, '    for (unsigned row = 0; row < Rows; ++row) {\n        output[row] = -65536;\n    }\n', '')
    text = replace_once(text, '    uint64_t start = fenced_cycle();\n#if VL_CAP != 0 && !DFPVU',
                        r'''    uint64_t start = fenced_cycle();
#if DFPVU
    if (dfpvu_gemv(matrix, vector, output, Rows, Reduction)) {
        put_string("DFPVU command interface failed\n");
        return 3;
    }
#elif VL_CAP != 0''')
    text = replace_once(text,
                        '        vfloat32m1_t reduced = __riscv_vfredosum_vs_f32m1_f32m1(sums, zero, vl);',
                        '''#if UNORDERED
        vfloat32m1_t reduced = __riscv_vfredusum_vs_f32m1_f32m1(sums, zero, vl);
#else
        vfloat32m1_t reduced = __riscv_vfredosum_vs_f32m1_f32m1(sums, zero, vl);
#endif''')
    return text


def build_software(cohort):
    LOCAL.mkdir(exist_ok=True)
    LOGS.mkdir(exist_ok=True)
    work = LOCAL if cohort == 'main' else LOCAL / cohort
    work.mkdir(exist_ok=True)
    fixtures.ROWS, fixtures.REDUCTION = SHAPES[cohort]
    inputs = fixtures.generate(work)
    prefix = '' if cohort == 'main' else f'{cohort}-'
    (HERE / f"{prefix}inputs.json").write_text(json.dumps(inputs, indent=2) + "\n")
    common = ARA / "apps/common"
    kernels = ARA / "apps/dtype-matmul/kernel"
    program = work / "gemv.c"
    program.write_text(prepare_program(*SHAPES[cohort]))
    link = work / "link.ld"
    link.write_text((common / "arch.link.ld").read_text().replace("ALIGNMENT", "128"))
    results = []
    variants = {"dfpvu": (1, 0, 0), "ara-output": (0, 0, 0), "ara-vl4": (0, 4, 0),
                "ara-vl128": (0, 128, 0), "ara-vl128-unordered": (0, 128, 1)}
    if cohort != 'main':
        variants = {name: variants[name] for name in ('dfpvu', 'ara-vl128-unordered')}
    for name, (dfpvu, cap, unordered) in variants.items():
        elf = work / f"{name}.elf"
        sources = [common / "crt0.S", program, work / "fp32-data.S", common / "util.c"]
        if not dfpvu and cap == 0:
            sources.append(kernels / "sp-fmatmul.c")
        argv = ["clang", "--target=riscv64-unknown-elf", "-march=rv64gcv", "-mabi=lp64d",
                "-mcmodel=medany", "-mno-relax", "-ffreestanding", "-fno-vectorize", "-fno-slp-vectorize",
                "-ffunction-sections", "-fdata-sections", "-O3", "-nostdlib", "-fuse-ld=lld",
                f"-DDFPVU={dfpvu}", f"-DVL_CAP={cap}", f"-DUNORDERED={unordered}", "-DINTEGER=0",
                f"-I{HERE}", f"-I{PRIOR / 'freestanding'}", f"-I{common}", f"-I{kernels}",
                f"-Wl,-T,{link},--gc-sections,--build-id=none", "-o", str(elf), *map(str, sources)]
        code = run(argv, LOGS / f"{prefix}{name}-compile.txt", work, 60)
        if code:
            return code
        results.append({"name": name, "vl": cap or (4 if dfpvu else 1), "sha256": sha(elf),
                        "command": argv, "program_sha256": sha(program),
                        "expected_checksum": inputs["fp32"]["expected_checksum"]})
    (HERE / f"{prefix}elf-manifest.json").write_text(json.dumps(results, indent=2) + "\n")
    return 0


def measure(executable, names, label, cohort):
    prefix = '' if cohort == 'main' else f'{cohort}-'
    work = LOCAL if cohort == 'main' else LOCAL / cohort
    simulations = json.loads((HERE / f"{prefix}elf-manifest.json").read_text())
    results = []
    for program in simulations:
        name = program["name"]
        if names and name not in names:
            continue
        elf = work / f"{name}.elf"
        assert sha(elf) == program["sha256"]
        log = LOGS / f"{label}-{name}.txt"
        argv = [str(executable), "-c", "1000000", "-l", f"ram,{elf},elf"]
        isolation = LOCAL / f"{label}-{name}-run"
        isolation.mkdir()
        code = run(argv, log, isolation, 240)
        text = log.read_text()
        match = re.search(r"RESULT cycles=(\d+) vl=(\d+) vlen_bytes=(\d+) mismatches=(\d+) checksum=(\d+)", text)
        values = (dict(zip(("cycles", "vl", "vlen_bytes", "mismatches", "checksum"), map(int, match.groups())))
                  if match else None)
        verified = bool(code == 0 and values and values["cycles"] > 0 and values["vl"] == program["vl"]
                        and values["vlen_bytes"] == 512 and values["mismatches"] == 0
                        and values["checksum"] == program["expected_checksum"] and "SUCCESS" in text)
        results.append({"name": name, "verified": verified, "values": values, "exit_code": code,
                        "command": argv, "log": str(log.relative_to(HERE)), "log_sha256": sha(log),
                        "elf_sha256": sha(elf), "executable_sha256": sha(executable)})
        (HERE / f"{label}-results.json").write_text(json.dumps(results, indent=2) + "\n")
        print(name, code, values, verified, flush=True)
    assert results
    return int(not all(r["verified"] for r in results))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    software = sub.add_parser("software")
    software.add_argument("--cohort", choices=SHAPES, default="main")
    sim = sub.add_parser("measure")
    sim.add_argument("--tag", required=True)
    sim.add_argument("--stock", action="store_true")
    sim.add_argument("--object", default="obj")
    sim.add_argument("--cohort", choices=SHAPES, default="main")
    sim.add_argument("names", nargs="*")
    args = parser.parse_args()
    if args.mode == "software":
        return build_software(args.cohort)
    executable = (BASE if args.stock else LOCAL / args.object) / "Vara_tb_verilator"
    return measure(executable, args.names, args.tag, args.cohort)


if __name__ == "__main__":
    raise SystemExit(main())
