#!/usr/bin/env python3
"""Build RVV GEMV baselines that explicitly reuse the input vector across rows."""
import argparse
import json
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
FROZEN = HERE.parents[1] / "review_system_20261203"
sys.path.insert(0, str(FROZEN))
from experiment import SHAPES, replace_once, run, sha  # noqa: E402


def kernel(reduction, lmul, unroll):
    lanes = 128 * lmul
    chunks = reduction // lanes
    vf = f"f32m{lmul}"
    load = f"__riscv_vle32_v_{vf}"
    dtype = f"vfloat32m{lmul}_t"
    lines = ["__attribute__((noinline)) static void gemv_reuse(size_t vl) {",
             f"    vfloat{vf[1:]}_t zero = __riscv_vfmv_v_f_{vf}(0.0f, vl);"]
    for chunk in range(chunks):
        lines.append(f"    {dtype} x{chunk} = {load}(vector + {chunk * lanes}, vl);")
    if unroll == 1:
        lines += ["    for (unsigned row = 0; row < Rows; ++row) {",
                  "        const element_t *source_row = matrix + row * Reduction;",
                  f"        {dtype} sum = zero;"]
        for chunk in range(chunks):
            lines += [f"        {dtype} a{chunk} = {load}(source_row + {chunk * lanes}, vl);",
                      f"        sum = __riscv_vfmacc_vv_{vf}(sum, a{chunk}, x{chunk}, vl);"]
        lines += [f"        vfloat32m1_t reduced = __riscv_vfredusum_vs_{vf}_f32m1(sum, "
                  "__riscv_vfmv_v_f_f32m1(0.0f, 1), vl);",
                  "        output[row] = __riscv_vfmv_f_s_f32m1_f32(reduced);", "    }", "}", ""]
        return "\n".join(lines)
    lines.append(f"    for (unsigned row = 0; row < Rows; row += {unroll}) {{")
    for r in range(unroll):
        lines.append(f"        {dtype} sum{r} = zero;")
    for chunk in range(chunks):
        for r in range(unroll):
            lines += [f"        {dtype} a{chunk}_{r} = "
                      f"{load}(matrix + (row + {r}) * Reduction + {chunk * lanes}, vl);",
                      f"        sum{r} = __riscv_vfmacc_vv_{vf}(sum{r}, a{chunk}_{r}, x{chunk}, vl);"]
    for r in range(unroll):
        lines.append(f"        vfloat32m1_t reduced{r} = __riscv_vfredusum_vs_{vf}_f32m1(sum{r}, "
                     "__riscv_vfmv_v_f_f32m1(0.0f, 1), vl);")
    for r in range(unroll):
        lines.append(f"        output[row + {r}] = __riscv_vfmv_f_s_f32m1_f32(reduced{r});")
    lines += ["    }", "}", ""]
    return "\n".join(lines)


def build_cohort(cohort, append):
    rows, reduction = SHAPES[cohort]
    frozen = FROZEN / "local"
    prefix = "" if cohort == "main" else f"{cohort}-"
    template = next(r for r in json.loads((FROZEN / f"{prefix}elf-manifest.json").read_text())
                    if r["name"] == "ara-vl128-unordered")
    if cohort != "main":
        frozen /= cohort
    base = frozen / "gemv.c"
    assert sha(base) == template["program_sha256"]
    work = HERE / "local" / cohort
    work.mkdir(parents=True, exist_ok=True)
    out = HERE / f"{cohort}-baselines.json"
    records = json.loads(out.read_text()) if append else []
    sizes = sorted({1, reduction // 128})
    variants = [("intrinsics", lmul, 1) for lmul in sizes] + [("intrinsics", 1, 4)]
    fixed = [("fixed", lmul, 1) for lmul in sizes]
    aligned = [("aligned", lmul, 1) for lmul in sizes if lmul > 1]
    for implementation, lmul, unroll in aligned if append else variants + fixed + aligned:
        assert rows % unroll == 0
        name = f"ara-reuse-m{lmul}" if implementation == "intrinsics" else f"ara-{implementation}-m{lmul}"
        if unroll > 1:
            name += f"-u{unroll}"
        src = work / (name + ".c")
        elf = src.with_suffix(".elf")
        if implementation in ("fixed", "aligned"):
            body = f"#define REDUCTION {reduction}\n#define LMUL {lmul}\n"
            body += f"#define ALIGNED_REDUCTION {int(implementation == 'aligned')}\n"
            body += (HERE / "fixed-vl.c").read_text()
            entry = "    gemv_fixed_vl(matrix, vector, output, vl);"
        else:
            body = kernel(reduction, lmul, unroll)
            entry = "    gemv_reuse(vl);"
        code = replace_once(base.read_text(), "int main(void) {", body + "\nint main(void) {")
        code = replace_once(code, "size_t vl = __riscv_vsetvl_e32m1(VL_CAP);",
                            f"size_t vl = __riscv_vsetvl_e32m{lmul}(VL_CAP);")
        code = replace_once(code, "    gemv_reduction_axis(vl);", entry)
        src.write_text(code)
        argv = template["command"].copy()
        argv[argv.index(str(base))] = str(src)
        argv[argv.index("-o") + 1] = str(elf)
        argv[argv.index("-DVL_CAP=128")] = f"-DVL_CAP={128 * lmul}"
        log = HERE / f"{cohort}-{name}-build.txt"
        assert run(argv, log, work, 60) == 0, log
        records.append({"name": name, "vl": 128 * lmul, "sha256": sha(elf),
                        "command": argv, "program_sha256": sha(src),
                        "expected_checksum": template["expected_checksum"]})
    out.write_text(json.dumps(records, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohort", nargs="*", choices=SHAPES)
    parser.add_argument("--append-aligned", action="store_true")
    args = parser.parse_args()
    for cohort in args.cohort:
        build_cohort(cohort, args.append_aligned)
