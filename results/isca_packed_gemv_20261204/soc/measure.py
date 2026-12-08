#!/usr/bin/env python3
"""Build and verify cold, matched GEMV trace runs on the frozen Ara shell."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import shlex
import struct
import subprocess

from build import ARA, BASE, HERE, PACKED, sha, simulator_name

LOCAL = HERE / "local"
FIXTURES = PACKED / "local/fixtures"
COMMON = ARA / "apps/common"
HEADER = struct.Struct("<5I")
ARMS = ("p16", "p16-expanded", "fp16", "fp16-expanded", "bf16", "bf16-expanded", "fp32")
COUNTERS = ("cycles", "engine_cycles", "vector_beats", "weight_beats", "output_beats",
            "mac_events", "exchange_events", "mismatches", "checksum")


def run(command, cwd, logfile, timeout):
    with logfile.open("w") as log:
        print(shlex.join(map(str, command)), file=log, flush=True)
        try:
            return subprocess.run(command, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                                  timeout=timeout).returncode
        except subprocess.TimeoutExpired:
            print("TIMEOUT", file=log)
            return 124


def make_elf(path, work, arm_sha, streaming, firmware=None):
    payload = path.read_bytes()
    magic, rows, k, fmt, posit = HEADER.unpack_from(payload)
    if (magic != 0x564d4550 or not 0 < rows < 65536 or rows % 8 or not 0 < k <= 8192 or
            k % 4 or fmt > 3 or posit > 1 or (posit and fmt > 1) or (not posit and fmt == 1)):
        raise ValueError(f"Invalid fixture header: {path}")
    if sha(path) != arm_sha:
        raise ValueError(f"Trace fixture checksum changed: {path}")
    weight_bytes = rows * k * (4 if fmt == 0 else 2)
    vector_offset = HEADER.size + weight_bytes
    expected_offset = vector_offset + 4 * k
    if len(payload) != expected_offset + 4 * rows:
        raise ValueError(f"Unexpected fixture payload size: {path}")
    checksum = 2166136261
    for (word,) in struct.iter_unpack("<I", payload[expected_offset:]):
        checksum = ((checksum ^ word) * 16777619) & 0xffffffff
    assembly = work / "data.S"
    asm = ['.section .rodata.fixture,"a",@progbits']
    for name, offset, size in [("matrix", HEADER.size, weight_bytes), ("vector", vector_offset, 4 * k),
                               ("expected", expected_offset, 4 * rows)]:
        asm.extend([".balign 128", f".globl {name}", f"{name}:",
                    f".incbin {json.dumps(str(path))}, {offset}, {size}"])
    assembly.write_text("\n".join(asm) + "\n")
    link = work / "link.ld"
    original = (COMMON / "arch.link.ld").read_text()
    if original.count("0x02000000") != 1:
        raise ValueError("Cannot find the original Ara linker memory range")
    link.write_text(original.replace("ALIGNMENT", "128").replace("0x02000000", "0x00100000") +
                    '\nASSERT(l2_alloc_base <= ORIGIN(L2) + LENGTH(L2) - 0x1000, "stack reserve exceeded")\n')
    elf = work / "firmware.elf"
    command = ["clang", "--target=riscv64-unknown-elf", "-march=rv64gcv", "-mabi=lp64d",
               "-mcmodel=medany", "-mno-relax", "-ffreestanding", "-fno-builtin", "-O3",
               "-ffunction-sections", "-fdata-sections", "-nostdlib", "-fuse-ld=lld",
               f"-DM={rows}", f"-DK={k}", f"-DFORMAT={fmt}", f"-DPOSIT={posit}",
               f"-DSTREAMING={int(streaming)}", f"-I{COMMON}", f"-Wl,-T,{link},--gc-sections,--build-id=none",
               "-o", elf, COMMON / "crt0.S", firmware or HERE / "firmware.c", assembly]
    compile_log = work / "compile.log"
    if run(command, work, compile_log, 60) != 0:
        raise RuntimeError(compile_log.read_text())
    return elf, {"m": rows, "k": k, "format": fmt, "posit": bool(posit), "checksum": checksum,
                 "streaming": streaming, "weight_bytes": weight_bytes, "fixture_sha256": arm_sha,
                 "elf_sha256": sha(elf), "compile_command": list(map(str, command))}


def measure(job):
    fixture, manifest_arm, streaming, red, grant_interval, shared_service = job
    arm = manifest_arm["arm"]
    case = f"{fixture.name}-{arm}-{'stream' if streaming else 'fill'}{'-red' if red else ''}"
    if shared_service:
        case += f"-shared{grant_interval}"
    elif grant_interval != 1:
        case += f"-grant{grant_interval}"
    work = LOCAL / "runs" / case
    work.mkdir(parents=True, exist_ok=True)
    elf, info = make_elf(fixture / f"{arm}.bin", work, manifest_arm["sha256"], streaming)
    binary = (BASE if red else LOCAL / simulator_name(grant_interval, shared_service)) / "Vara_tb_verilator"
    log = HERE / "logs" / f"{case}.log"
    command = [binary, "-c", "1000000", "-l", f"ram,{elf},elf"]
    code = run(command, work, log, 240)
    text = log.read_text()
    match = re.search(r"^RESULT " + " ".join(fr"{name}=(\d+)" for name in COUNTERS) + "$", text, re.M)
    values = dict(zip(COUNTERS, map(int, match.groups()))) if match else None
    if red:
        verified = (values is None and f"INTERFACE status={0x44504600}\n" in text and
                    "*** FAILED *** (tohost = 2)" in text)
    else:
        rows, k = info["m"], info["k"]
        expected = {"vector_beats": k // 4, "weight_beats": info["weight_bytes"] // 16,
                    "output_beats": rows // 4, "mac_events": rows * k // 4,
                    "exchange_events": (k + rows) // 4 if info["posit"] else 0,
                    "mismatches": 0, "checksum": info["checksum"]}
        verified = bool(values and code == 0 and "*** SUCCESS ***" in text and
                        0 < values["engine_cycles"] < values["cycles"] and
                        all(values[key] == expected[key] for key in expected))
    result = dict(info, fixture=fixture.name, arm=arm, grant_interval=grant_interval,
                  counters=values, verified=verified, red=red, shared_service=shared_service,
                  exit_code=code, simulator_sha256=sha(binary), command=list(map(str, command)),
                  log=str(log.relative_to(HERE)), log_sha256=sha(log))
    print(f"{case}: {values}, verified={verified}", flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixtures", nargs="+")
    parser.add_argument("--arm", action="append", choices=ARMS)
    parser.add_argument("--mode", choices=("stream", "fill", "both"), default="stream")
    parser.add_argument("--red", action="store_true", help="check that the old engine rejects the packed ABI")
    parser.add_argument("--grant-interval", choices=(1, 4), type=int, default=1)
    parser.add_argument("--shared-service", action="store_true")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--name", default="results")
    args = parser.parse_args()
    if args.red and (args.grant_interval != 1 or args.shared_service):
        parser.error("the frozen red build has the original unthrottled SRAM arbiter")
    if not Path(args.name).name == args.name or args.name in (".", ".."):
        parser.error("name must be a single path component")
    (HERE / "logs").mkdir(exist_ok=True)
    jobs = []
    for name in args.fixtures:
        fixture = FIXTURES / name
        manifest = json.loads((fixture / "manifest.json").read_text())
        for arm in manifest["arms"]:
            if arm["arm"] in (args.arm or ARMS):
                jobs.extend((fixture, arm, mode, args.red, args.grant_interval, args.shared_service) for mode in
                            ([True, False] if args.mode == "both" else [args.mode == "stream"]))
    if not jobs:
        parser.error("no matching trace arms")
    results = []
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for result in pool.map(measure, jobs):
            results.append(result)
            (HERE / f"{args.name}.json").write_text(json.dumps(results, indent=2) + "\n")
    return int(not all(result["verified"] for result in results))


if __name__ == "__main__":
    raise SystemExit(main())
