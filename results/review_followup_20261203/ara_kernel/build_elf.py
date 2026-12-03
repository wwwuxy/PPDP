#!/usr/bin/env python3
"""Build six bare-metal GEMV programs against the fixed Ara app sources."""

import hashlib
import json
import os
import shlex
import subprocess
from pathlib import Path

from disassemble import disassemble
from generate_inputs import generate


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    experiment = Path(__file__).resolve().parent
    local = experiment / "local"
    local.mkdir(exist_ok=True)
    inputs = generate(local)
    (experiment / "inputs.json").write_text(json.dumps(inputs, indent=2) + "\n")
    ara = (experiment / "../../review_supplement_20261202/local/ara").resolve()
    common = ara / "apps/common"
    kernels = ara / "apps/dtype-matmul/kernel"
    clang = os.environ.get("ARA_CC", "clang")
    readelf = os.environ.get("ARA_READELF", "readelf")
    llvm = os.environ.get("ARA_LLVM_LIBRARY", "libLLVM.so.20.1")
    link = local / "link.ld"
    link.write_text((common / "arch.link.ld").read_text().replace("ALIGNMENT", "128"))

    versions = {tool: subprocess.check_output([tool, "--version"], text=True).splitlines()[0]
                for tool in (clang, "ld.lld", readelf)}
    records = []
    for dtype, kernel in (("fp32", "sp-fmatmul.c"), ("int32", "sp-imatmul.c")):
        integer = int(dtype == "int32")
        for variant, cap in (("output-axis", 0), ("reduction-vl4", 4), ("reduction-vl128", 128)):
            name = f"{dtype}-{variant}"
            elf = local / f"{name}.elf"
            sources = [common / "crt0.S", experiment / "gemv.c", local / f"{dtype}-data.S", kernels / kernel,
                       common / "util.c"]
            command = [clang, "--target=riscv64-unknown-elf", "-march=rv64gcv", "-mabi=lp64d",
                       "-mcmodel=medany", "-mno-relax", "-ffreestanding", "-fno-vectorize", "-fno-slp-vectorize",
                       "-ffunction-sections", "-fdata-sections", "-O3", "-nostdlib", "-fuse-ld=lld",
                       f"-DINTEGER={integer}", f"-DVL_CAP={cap}",
                       f"-I{experiment / 'freestanding'}", f"-I{common}", f"-I{kernels}",
                       f"-Wl,-T,{link},--gc-sections,--build-id=none", "-o", str(elf), *map(str, sources)]
            result = subprocess.run(command, cwd=local, capture_output=True, text=True, timeout=45)
            (local / f"{name}-build.txt").write_text(shlex.join(command) + "\n" + result.stdout + result.stderr)
            result.check_returncode()
            output, instructions = disassemble(elf, readelf, llvm)
            (local / f"{name}.disasm.txt").write_text(output)
            assert "<undecoded>" not in output
            program_headers = subprocess.check_output([readelf, "-W", "-h", "-l", str(elf)], text=True)
            (local / f"{name}.readelf.txt").write_text(program_headers)
            instructions = [line.replace("\t", " ") for line in instructions]
            mnemonics = ("vsetvli", "vsetivli", "vle32.v", "vse32.v", "vfmacc.vf", "vfmacc.vv",
                         "vfredosum.vs", "vmacc.vx", "vmacc.vv", "vredsum.vs")
            selected = {mnemonic: next((line for line in instructions if line.startswith(mnemonic + " ")), None)
                        for mnemonic in mnemonics}
            required = (("vfmacc.vf", "vse32.v") if not integer else ("vmacc.vx", "vse32.v")) if cap == 0 else (
                ("vfmacc.vv", "vfredosum.vs") if not integer else ("vmacc.vv", "vredsum.vs"))
            assert all(selected[mnemonic] for mnemonic in (*required, "vle32.v")), selected
            records.append({"dtype": dtype, "variant": variant, "avl": cap or 1, "expected_mismatches": 0,
                            "compile_exit": result.returncode, "elf_sha256": sha256(elf),
                            "disassembly_sha256": sha256(local / f"{name}.disasm.txt"),
                            "expected_checksum": inputs[dtype]["expected_checksum"],
                            "rvv_instructions": {name: value for name, value in selected.items() if value},
                            "compile_command": shlex.join(command),
                            "source_sha256": {path.name: sha256(path) for path in [*sources, link, kernels / kernel.replace('.c', '.h'),
                                              common / "util.h", common / "encoding.h", experiment / "freestanding/string.h"]}})
            print(f"{name}: linked and disassembled with exit {result.returncode}", flush=True)

    manifest = {"ara_commit": "34bd3bc152421b4601a7bf3d6e8e91ffb545c99e", "tools": versions,
                "disassembly_library": llvm, "software_builds": records}
    (experiment / "elf-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    main()
