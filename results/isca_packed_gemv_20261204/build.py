#!/usr/bin/env python3
"""Build the simulation harness from the frozen RTL and FPnew checkout."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = HERE.parent / "review_supplement_20261202/local"
FPNEW = BASE / "ara/hardware/deps/fpnew"
CELLS = BASE / "ara/hardware/deps/common_cells"
FROZEN = BASE / "followup-division-production/vsrc/PvuTop.sv"
VERILATOR = ROOT / "software/verilator_src"
DEPENDENCIES = [
    CELLS / "src/cf_math_pkg.sv",
    CELLS / "src/lzc.sv",
    *(FPNEW / "src" / f"{mod}.sv" for mod in
      ("fpnew_pkg", "fpnew_classifier", "fpnew_rounding", "fpnew_fma")),
    FROZEN,
]
MODULES = [HERE / f"{mod}.sv" for mod in ("ordered_mac", "posit_exchange", "packed_gemv")]


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", default="obj")
    parser.add_argument("--prefetch-tiles", action="store_true")
    parser.add_argument("--serialize-chains", action="store_true")
    parser.add_argument("--batch", type=int, choices=(1, 2, 4), default=1)
    parser.add_argument("--optimize-simulator", action="store_true")
    args = parser.parse_args()
    tag = args.tag
    assert Path(tag).name == tag
    assert sha(FROZEN) == "c755cedbf8187bf7a65b064b3723283c014540c88dd9caca553501a0e3d483d6"
    inputs = [*DEPENDENCIES, *MODULES, HERE / "compare_top.sv", HERE / "drive.cpp"]
    obj = HERE / "local" / tag
    obj.parent.mkdir(exist_ok=True)
    cflags = f"-DPACKED_BATCH={args.batch}"
    if args.optimize_simulator:
        cflags += " -O2 -march=native"
    command = [VERILATOR / "bin/verilator", "--cc", "--exe", "--build",
               "--top-module", "compare_top", "--Mdir", obj, "-j", "10", "-O3",
               f"-GPrefetchTiles={int(args.prefetch_tiles)}",
               f"-GInterleaveChains={int(not args.serialize_chains)}",
               f"-GBatch={args.batch}", "-CFLAGS", cflags,
               "-Wno-fatal", "-Wno-UNOPTFLAT", "-Wno-WIDTH", "-Wno-WIDTHCONCAT",
               f"-I{CELLS}/include", *inputs]
    stem = "build" if tag == "obj" else f"build-{tag}"
    with (HERE / f"{stem}.log").open("w") as log:
        print(shlex.join(map(str, command)), file=log, flush=True)
        code = subprocess.run(command, cwd=HERE, stdout=log, stderr=subprocess.STDOUT,
                              env=dict(os.environ, VERILATOR_ROOT=str(VERILATOR)), timeout=720).returncode
    if code:
        raise SystemExit(code)
    manifest = {"inputs": {str(p.relative_to(ROOT)): sha(p) for p in inputs},
                "command": list(map(str, command)), "binary_sha256": sha(obj / "Vcompare_top")}
    (HERE / f"{stem}.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    main()
