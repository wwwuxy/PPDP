#!/usr/bin/env python3
"""Measure existing MAX_VECTOR_SIZE elaboration and exact P32 active-prefix behavior.

All generated copies, tools, build outputs and logs stay below this directory.
No SoftPosit dependency; integer expected results use an exact Fraction decoder.
"""
import argparse
from datetime import datetime, timezone
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
SHARED = REPO / "results/review_supplement_20261202/local"
LOCAL = HERE / "local"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def decode_p32(bits):
    """Exact positive Posit32/es2 decoding: useed=16, two exponent bits."""
    if bits == 0:
        return Fraction(0)
    if not 0 < bits < 0x80000000:
        raise ValueError("positive finite encoding required")
    cursor = 30
    regime_bit = (bits >> cursor) & 1
    run = 0
    while cursor >= 0 and ((bits >> cursor) & 1) == regime_bit:
        run += 1
        cursor -= 1
    regime = run - 1 if regime_bit else -run
    if cursor >= 0:
        cursor -= 1  # terminating regime bit, when present
    exponent = 0
    for _ in range(2):
        exponent <<= 1
        if cursor >= 0:
            exponent |= (bits >> cursor) & 1
            cursor -= 1
    fraction_bits = cursor + 1
    fraction = Fraction((1 << fraction_bits) + (bits & ((1 << fraction_bits) - 1)),
                        1 << fraction_bits)
    scale = 4 * regime + exponent
    return fraction * (Fraction(2) ** scale)


def encode_exact_integer(value):
    target = Fraction(value)
    lo, hi = 0, 0x7fffffff
    while lo < hi:
        mid = (lo + hi) // 2
        if decode_p32(mid) < target:
            lo = mid + 1
        else:
            hi = mid
    if decode_p32(lo) != target:
        raise ValueError(f"integer {value} is not exactly represented")
    return lo


def generate_driver(lanes, directory):
    selectors = [0, *range(1, min(lanes, 7) + 1)]
    rows = []
    for opcode in (5, 11):
        for selector in selectors:
            active = lanes if selector == 0 else selector
            expected_integer = active + (1 if opcode == 11 else 0)
            rows.append({"id": len(rows) + 1, "opcode": opcode, "vector_size": selector,
                         "active_prefix": active, "initial_accumulator_integer": 1 if opcode == 11 else 0,
                         "expected_integer": expected_integer,
                         "expected_bits": f"0x{encode_exact_integer(expected_integer):08x}"})
    save(directory / "cases.json", rows)
    assignments = "\n".join(
        f"  d.io_posit_i1_{i} = 0x40000000u; d.io_posit_i2_{i} = 0x40000000u;\n"
        f"  d.io_float_i_{i} = 0; d.io_float_i2_{i} = 0;" for i in range(lanes))
    entries = ",\n".join("  {%d,%d,%d,%d,0x%08xu}" %
        (r["id"], r["opcode"], r["vector_size"], r["active_prefix"], int(r["expected_bits"], 16)) for r in rows)
    text = r'''#include "VPvuTop.h"
#include "verilated.h"
#include <cstdint>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <stdexcept>
struct Case { unsigned id, op, selector, active; uint32_t expected; };
const Case cases[] = {
ENTRIES
};
static void tick(VPvuTop &d) { d.clock=1; d.eval(); d.clock=0; d.eval(); }
int main(int argc, char **argv) {
  if (argc != 2) return 2;
  VerilatedContext context; VPvuTop d(&context);
  std::ofstream events(argv[1]);
  if (!events) return 2;
  events << "id,opcode,vector_size,active_prefix,expected_bits,actual_bits,tag,returned_opcode,accept_edge,retire_edge,match\n";
  d.clock=0; d.reset=1; d.io_in_valid=0; d.io_out_ready=1;
  d.io_Isposit=1; d.io_Outposit=1; d.io_float_mode=3; d.io_float_posit=0;
  d.io_src_posit_width=32; d.io_dst_posit_width=32; d.io_vector_size=0;
  d.io_in_tag=0; d.io_op=5; d.io_posit_i3=0;
ASSIGNMENTS
  d.eval(); tick(d); tick(d); d.reset=0; d.eval();
  unsigned mismatches=0, protocol_errors=0, edge=0;
  for (const auto &c: cases) {
    d.io_in_tag=c.id; d.io_op=c.op; d.io_vector_size=c.selector;
    d.io_posit_i3=(c.op==11 ? 0x40000000u : 0); d.io_in_valid=1;
    bool accepted=false, retired=false;
    unsigned accept_edge=0;
    for (unsigned wait=0; wait<1000 && !retired; ++wait) {
      ++edge; d.eval();
      const bool take=d.io_in_valid && d.io_in_ready;
      if (take) { accepted=true; accept_edge=edge; }
      if (d.io_out_valid && d.io_out_ready) {
        bool protocol=accepted && d.io_out_tag==c.id && d.io_out_op==c.op;
        bool match=protocol && d.io_posit_dot_o==c.expected;
        if (!protocol) ++protocol_errors;
        if (!match) ++mismatches;
        events << std::dec << c.id << ',' << c.op << ',' << c.selector << ',' << c.active << ','
          << "0x" << std::hex << std::setw(8) << std::setfill('0') << c.expected << ','
          << "0x" << std::setw(8) << d.io_posit_dot_o << ',' << std::dec
          << d.io_out_tag << ',' << unsigned(d.io_out_op) << ',' << accept_edge << ',' << edge << ',' << match << '\n';
        retired=true;
      }
      tick(d);
      if (take) d.io_in_valid=0;
    }
    if (!retired) { ++protocol_errors; std::cerr << "TIMEOUT id=" << c.id << '\n'; }
  }
  d.final();
  std::cout << "{\"cases\":" << sizeof(cases)/sizeof(cases[0]) << ",\"mismatches\":" << mismatches
            << ",\"protocol_errors\":" << protocol_errors << ",\"exit_code\":" << ((mismatches || protocol_errors) ? 1:0) << "}\n";
  return (mismatches || protocol_errors) ? 1 : 0;
}
'''.replace("ENTRIES", entries).replace("ASSIGNMENTS", assignments)
    path = directory / "probe.cpp"
    path.write_text(text)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lanes", type=int, nargs="+", default=[1, 2, 4, 8, 16])
    parser.add_argument("--skip-elaboration", action="store_true")
    parser.add_argument("--skip-build", action="store_true")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--stage-timeout-seconds", type=int, default=900)
    parser.add_argument("--emission-mode", choices=("none", "all"), default="none")
    args = parser.parse_args()
    attempt_suffix = "" if args.emission_mode == "none" else "-all"
    manifest_path = HERE / f"manifest{attempt_suffix}.json"
    LOCAL.mkdir(exist_ok=True)
    (HERE / "logs").mkdir(exist_ok=True)
    toolchain = LOCAL / "toolchain"
    toolchain.mkdir(exist_ok=True)
    # Copy all mutable sbt caches; shared wrappers and original caches stay untouched.
    for name in ["bin", "sbt-boot", "sbt-global", "ivy", "coursier", "repositories", "sbt-launch-1.10.6.jar"]:
        source, destination = SHARED / name, toolchain / name
        if source.exists() and not destination.exists():
            if source.is_dir():
                shutil.copytree(source, destination)
            else:
                shutil.copy2(source, destination)
    # firtool wrapper computes paths relative to itself. Use the read-only shared
    # wrapper directly through CHISEL_FIRTOOL_PATH instead of copying its runtime.
    env = dict(os.environ, PATH=str(toolchain / "bin") + os.pathsep + os.environ["PATH"],
               CHISEL_FIRTOOL_PATH=str(SHARED / "bin"), DFPVU_PRESERVE_AGGREGATE=args.emission_mode,
               COURSIER_CACHE=str(toolchain / "coursier"))
    verilator = REPO.parent / "software/verilator_src/bin/verilator"
    env["VERILATOR_ROOT"] = str(verilator.parent.parent)
    source_paths = [*sorted((REPO / "src").rglob("*")), REPO / "build.sbt", REPO / "makefile", REPO / ".config", REPO / "clean_line.py", REPO / "project/build.properties"]
    originals = {str(p.relative_to(REPO)): sha(p) for p in source_paths if p.is_file()}
    manifest = {"started_utc": datetime.now(timezone.utc).isoformat(), "source_sha256_before": originals,
                "changes_in_each_copy": "only src/main/scala/pvu/Elaborate.scala existing MAX_VECTOR_SIZE constant",
                "preserve_aggregate": args.emission_mode, "attempt_suffix": attempt_suffix, "runtime_vector_size_bits": 3,
                "scope": "P32/es2 Posit arithmetic; no IEEE input/output arithmetic or new interface semantics",
                "shared_firtool": str(SHARED / "bin/firtool"),
                "stage_timeout_seconds": args.stage_timeout_seconds,
                "runner_sha256": sha(Path(__file__)),
                "expected_integer_encoding": {str(i): f"0x{encode_exact_integer(i):08x}" for i in range(1, 33)},
                "decoder_check": {f"0x{b:08x}": str(decode_p32(b)) for b in (0x40000000,0x48000000,0x50000000,0x58000000,0x60000000)},
                "commands": [], "results": []}
    save(manifest_path, manifest)

    def run(name, command, cwd):
        log = HERE / "logs" / (name + ".txt")
        argv = list(map(str, command))
        print(name + ": " + shlex.join(argv), flush=True)
        start = time.monotonic()
        timed_out = False
        timeout_identity = None
        with log.open("w") as output:
            output.write("$ " + shlex.join(argv) + "\n")
            output.flush()
            process = subprocess.Popen(argv, cwd=cwd, env=env, stdout=output,
                                       stderr=subprocess.STDOUT, start_new_session=True)
            stat_path = Path(f"/proc/{process.pid}/stat")
            stat = stat_path.read_text()
            start_ticks = stat[stat.rfind(")") + 2:].split()[19]
            try:
                code = process.wait(timeout=args.stage_timeout_seconds)
            except subprocess.TimeoutExpired:
                timed_out = True
                stat = stat_path.read_text()
                current_ticks = stat[stat.rfind(")") + 2:].split()[19]
                process_group = os.getpgid(process.pid)
                timeout_identity = {"pid": process.pid, "start_ticks_before": start_ticks,
                                    "start_ticks_at_timeout": current_ticks, "process_group": process_group,
                                    "actual_argv_at_timeout": Path(f"/proc/{process.pid}/cmdline").read_bytes().decode(errors="replace").strip("\0").split("\0")}
                if current_ticks != start_ticks or process_group != process.pid:
                    raise RuntimeError("Refusing timeout signal: process identity or isolated group changed")
                output.write(f"\nTIMEOUT after {args.stage_timeout_seconds} seconds; verified identity={json.dumps(timeout_identity)}\n")
                output.flush()
                os.killpg(process_group, signal.SIGTERM)
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(process_group, signal.SIGKILL)
                    process.wait()
                code = 124
            output.write(f"\nprocess_exit_code={process.returncode}\nexit_code={code}\n")
        result = {"name": name, "argv": argv, "cwd": str(cwd), "exit_code": code,
                  "process_exit_code": process.returncode,
                  "timed_out": timed_out, "timeout_verified_identity": timeout_identity,
                  "seconds": round(time.monotonic() - start, 3), "log": str(log.relative_to(HERE)), "log_sha256": sha(log)}
        manifest["commands"].append(result)
        save(manifest_path, manifest)
        print(f"{name}: exit={code} seconds={result['seconds']}", flush=True)
        return code

    for lanes in args.lanes:
        label = f"lanes-{lanes}{attempt_suffix}"
        directory = LOCAL / label
        directory.mkdir(exist_ok=True)
        source = directory / "source"
        if not args.skip_elaboration:
            if source.exists():
                shutil.rmtree(source)
            source.mkdir()
            shutil.copytree(REPO / "src", source / "src")
            for filename in ("build.sbt", "makefile", ".config", "clean_line.py"):
                shutil.copy2(REPO / filename, source / filename)
            (source / "project").mkdir()
            shutil.copy2(REPO / "project/build.properties", source / "project/build.properties")
            elaborate = source / "src/main/scala/pvu/Elaborate.scala"
            text, count = re.subn(r"MAX_VECTOR_SIZE\s*=\s*4(?=\s*,)", f"MAX_VECTOR_SIZE = {lanes}", elaborate.read_text())
            if count != 1:
                raise RuntimeError("expected exactly one existing MAX_VECTOR_SIZE = 4 parameter")
            elaborate.write_text(text)
        result = {"MAX_VECTOR_SIZE": lanes, "copy": str(source.relative_to(HERE)),
                  "elaborate_scala_sha256": sha(source / "src/main/scala/pvu/Elaborate.scala"),
                  "vector_size_encodable_prefixes": sorted({lanes, *range(1,min(lanes,7)+1)}),
                  "vector_size_selector_to_prefix": {"0": lanes, **{str(i): i for i in range(1,min(lanes,7)+1)}},
                  "intermediate_prefixes_not_encodable": list(range(8,lanes))}
        manifest["results"].append(result)
        save(manifest_path, manifest)
        if not args.skip_elaboration:
            result["elaboration_exit"] = run(f"{label}-elaborate", ["make", "verilog"], source)
            if result["elaboration_exit"]:
                result["status"] = "ELABORATION_TIMEOUT" if result["elaboration_exit"] == 124 else "ELABORATION_FAIL"
                save(manifest_path, manifest)
                continue
        rtl = source / "vsrc/PvuTop.sv"
        if not rtl.exists():
            result["status"] = "NO_RTL"
            continue
        result["rtl_sha256"] = sha(rtl)
        match = re.search(r"input\s+\[([^\]]+)\]\s+io_vector_size", rtl.read_text())
        result["emitted_vector_size_range"] = match.group(1) if match else "not_found"
        driver = generate_driver(lanes, directory)
        result["driver_sha256"] = sha(driver)
        if not args.skip_build:
            command = [verilator, "--cc", "--exe", "--build", "--assert", "--top-module", "PvuTop",
                       "--Mdir", directory / "obj_dir", "-j", args.jobs, "-Wno-fatal", "-Wno-DECLFILENAME",
                       "-Wno-PINCONNECTEMPTY", "-Wno-UNUSEDSIGNAL", "-Wno-UNOPTFLAT", "-CFLAGS", "-std=c++17 -O1", rtl, driver]
            result["build_exit"] = run(f"{label}-build", command, source)
            if result["build_exit"]:
                result["status"] = "BUILD_TIMEOUT" if result["build_exit"] == 124 else "BUILD_FAIL"
                save(manifest_path, manifest)
                continue
        executable = directory / "obj_dir/VPvuTop"
        result["executable_sha256"] = sha(executable)
        result["behavior_exit"] = run(f"{label}-behavior", [executable, directory / "actual.csv"], source)
        result["status"] = "BEHAVIOR_TIMEOUT" if result["behavior_exit"] == 124 else "BEHAVIOR_FAIL" if result["behavior_exit"] else "PROBE_PASS"
        result["actual_csv_sha256"] = sha(directory / "actual.csv")
        save(manifest_path, manifest)
    manifest["source_sha256_after"] = {str(p.relative_to(REPO)): sha(p) for p in source_paths if p.is_file()}
    manifest["source_unchanged"] = manifest["source_sha256_before"] == manifest["source_sha256_after"]
    manifest["completed_utc"] = datetime.now(timezone.utc).isoformat()
    save(manifest_path, manifest)
    save(HERE / f"summary{attempt_suffix}.json", manifest["results"])
    print(json.dumps(manifest["results"], indent=2))
    return 0 if all(r["status"] == "PROBE_PASS" for r in manifest["results"]) else 1


if __name__ == "__main__":
    sys.exit(main())
