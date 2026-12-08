#!/usr/bin/env python3
"""Run register-reusing Ara GEMV on the packed comparison's real operands."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re

import numpy as np

from build import HERE, PACKED, sha, simulator_name
from measure import FIXTURES, HEADER, LOCAL, make_elf, run


def kernel(k, lmul, unroll):
    vl = 128 * lmul
    assert k % vl == 0
    chunks = k // vl
    w = lmul * (1 + chunks)
    sums = [w + lmul * (row + 1) for row in range(unroll)]
    assert sums[-1] + lmul <= 32
    regs = [f"t{row + 1}" for row in range(unroll)]
    asm = [f"vsetvli %[active],%[want],e32,m{lmul},ta,ma", "mv t0,%[x]"]
    for chunk in range(chunks):
        asm += [f"vle32.v v{lmul * (chunk + 1)},(t0)", f"addi t0,t0,{4 * vl}"]
    asm += ["1:", f"mv {regs[0]},%[a]"]
    for row, reg in enumerate(regs[1:], 1):
        asm.append(f"add {reg},{regs[row - 1]},%[stride]")
    for reg in sums:
        asm.append(f"vmv.v.i v{reg},0")
    for chunk in range(chunks):
        for row, reg in enumerate(regs):
            asm += [f"vle32.v v{w},({reg})",
                    f"vfmacc.vv v{sums[row]},v{w},v{lmul * (chunk + 1)}",
                    f"addi {reg},{reg},{4 * vl}"]
    for row, reg in enumerate(sums):
        asm += ["vmv.v.i v0,0", f"vfredusum.vs v0,v{reg},v0", "vfmv.f.s ft0,v0",
                f"fsw ft0,{4 * row}(%[y])"]
    asm += [f"mv %[a],{regs[-1]}", f"addi %[y],%[y],{4 * unroll}", "bne %[a],%[end],1b"]
    code = "\n".join(f'        "{instruction}\\n\\t"' for instruction in asm)
    clobbers = ", ".join(f'"{reg}"' for reg in ("memory", "ft0", "t0", *regs, *(f"v{i}" for i in range(32))))
    return f"""#define VECTOR_LENGTH {vl}
__attribute__((noinline)) static size_t project(const float *a, const float *x, float *y) {{
    size_t active;
    const float *end = a + M * K;
    asm volatile(
{code}
        : [active] "=&r" (active), [a] "+&r" (a), [y] "+&r" (y)
        : [x] "r" (x), [end] "r" (end), [stride] "r" ((size_t) K * 4),
          [want] "r" ((size_t) VECTOR_LENGTH)
        : {clobbers});
    return active;
}}
"""


def measure(job):
    weights, vector, reference, fixture_sha, label, lmul, unroll, grant = job
    m, k = weights.shape
    name = f"{label}-m{lmul}-u{unroll}-shared{grant}"
    work = LOCAL / "ara-trace" / name
    work.mkdir(parents=True, exist_ok=True)
    path = work / "fixture.bin"
    path.write_bytes(HEADER.pack(0x564d4550, m, k, 0, 0) + weights.astype("<f4").tobytes()
                     + vector.astype("<f4").tobytes() + reference.astype("<f4").tobytes())
    firmware = work / "ara_trace.c"
    firmware.write_text((HERE / "ara_trace.c").read_text())
    (work / "rvv_kernel.h").write_text(kernel(k, lmul, unroll))
    elf, info = make_elf(path, work, sha(path), True, firmware)
    binary = LOCAL / simulator_name(grant, True) / "Vara_tb_verilator"
    log = HERE / "logs" / (name + ".log")
    command = [binary, "-c", "1000000", "-l", f"ram,{elf},elf"]
    code = run(command, work, log, 240)
    content = log.read_text()
    match = re.search(r"^ARA cycles=([0-9a-f]{16}) output=([0-9a-f]+)$", content, re.M)
    if code or not match or "*** SUCCESS ***" not in content or len(match[2]) != 16 * m:
        raise RuntimeError(f"Ara run failed: {log}")
    words = np.array([int(match[2][i:i+16], 16) for i in range(0, len(match[2]), 16)], dtype="<u4")
    actual = words.view("<f4")
    nrmse = float(np.linalg.norm(reference - actual) / np.linalg.norm(reference))
    # RVV reduces in a different order. Account for floating-point rounding
    # against a scaled absolute forward-error bound on every result.
    absolute_products = np.abs(weights.astype(np.float64)) @ np.abs(vector.astype(np.float64))
    bound = (k + 4) * 2.0**-24 * absolute_products
    assert np.isfinite(actual).all() and (np.abs(reference - actual) <= bound).all(), log
    cycles = int(match[1], 16)
    print(name, cycles, nrmse, flush=True)
    return dict(info, label=label, packed_comparison_fixture_sha256=fixture_sha,
                cycles=cycles, lmul=lmul, unroll=unroll,
                grant_interval=grant, nrmse=nrmse, verified=True, log=str(log.relative_to(HERE)),
                log_sha256=sha(log), simulator_sha256=sha(binary), command=list(map(str, command)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--grant", type=int, nargs="+", choices=(1, 4), default=(1, 4))
    parser.add_argument("--depth", type=int, nargs="+", choices=(256, 3072), default=(256, 3072))
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--output", type=Path, default=HERE / "ara-real.json")
    args = parser.parse_args()
    jobs = []
    for k in args.depth:
        directory = FIXTURES / f"qwen3-0.6b-mlp-down_proj-32x{k}-t32"
        manifest = json.loads((directory / "manifest.json").read_text())
        arms = {row["arm"]: row for row in manifest["arms"]}
        assert arms["p16"]["weight_nrmse"] == 0
        fixture = directory / "fp32.bin"
        fixture_sha = sha(fixture)
        assert fixture_sha == arms["fp32"]["sha256"]
        payload = fixture.read_bytes()
        assert HEADER.unpack_from(payload) == (0x564d4550, 32, k, 0, 0)
        words = np.frombuffer(payload, dtype="<f4", offset=HEADER.size)
        weights = words[:32*k].reshape(4, k//4, 8, 4).transpose(0, 2, 1, 3).reshape(32, k)
        vector = words[32*k:33*k]
        reference = weights.astype(np.float64) @ vector.astype(np.float64)
        jobs.extend((weights, vector, reference, fixture_sha, f"qwen32x{k}", lmul, unroll, grant)
                    for lmul, unroll in ((1, 1), (1, 4), (2, 2)) for grant in args.grant)
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        results = list(pool.map(measure, jobs))
    args.output.write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    main()
