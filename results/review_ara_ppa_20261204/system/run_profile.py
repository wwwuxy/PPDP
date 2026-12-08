#!/usr/bin/env python3
"""Run the same exact GEMV cases and correlate bus probes with cycle CSR commits."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
import json
from pathlib import Path
import re
import sys


HERE = Path(__file__).resolve().parent
FROZEN = HERE.parents[1] / "review_system_20261203"
sys.path.insert(0, str(FROZEN))
from experiment import SHAPES, run, sha  # noqa: E402

TRACE = re.compile(r"\s*(\d+) 0x([0-9a-f]+) \w \(0x([0-9a-f]+)\) DASM")
RESULT = re.compile(r"RESULT cycles=(\d+) vl=(\d+) vlen_bytes=(\d+) mismatches=(\d+) checksum=(\d+)")
PHASES = ("idle", "load_vector", "load_tile", "mac_tile", "encode_result",
          "store_result", "complete", "fault")


def is_cycle(insn):
    # CSRRS rd, cycle, x0 (the expansion of rdcycle).
    return insn & 0xfffff07f == 0xc0002073


def window(path):
    trace = [tuple(int(part, base) for part, base in zip(match.groups(), (10, 16, 16)))
             for line in path.read_text().splitlines() if (match := TRACE.match(line))]
    markers = [(cycle, pc) for cycle, pc, insn in trace if is_cycle(insn)]
    (start, start_pc), (end, end_pc) = markers
    retired = Counter()
    for cycle, _, insn in trace:
        if not start <= cycle < end or is_cycle(insn):
            continue
        opcode, funct3, funct6 = insn & 127, (insn >> 12) & 7, insn >> 26
        if opcode == 0x07 and funct3 == 6:
            name = "rvv_vle32" if (insn >> 26) & 3 == 0 else "rvv_other_load_e32"
        elif opcode == 0x27 and funct3 == 6:
            name = "rvv_store_e32"
        elif opcode != 0x57:
            name = "scalar"
        elif funct3 == 7:
            name = "rvv_config"
        elif funct3 == 1 and funct6 in (1, 3):
            name = "rvv_unordered_sum" if funct6 == 1 else "rvv_ordered_sum"
        elif funct3 == 1 and funct6 == 0b101100:
            name = "rvv_vfmacc_vv"
        else:
            name = "rvv_other_arithmetic_or_move"
        retired[name] += 1
    return start, end, start_pc, end_pc, dict(retired)


def summarize(path, start, end):
    counters, phases, activities = Counter(), Counter(), Counter()
    previous = start - 1
    first_issue = None
    last_pvu_result = None
    with path.open(newline="") as stream:
        for row in csv.DictReader(stream):
            record = {name: int(value) for name, value in row.items()}
            cycle = record.pop("cycle")
            if cycle < start:
                continue
            if cycle >= end:
                break
            assert cycle == previous + 1
            previous = cycle
            phase = PHASES[record.pop("engine_phase")]
            phases[phase] += 1
            counters.update(record)
            counters["sram_axi_read"] += record["sram_req"] and not record["sram_we"]
            counters["sram_axi_write"] += record["sram_req"] and record["sram_we"]
            counters["cpu_ara_accept"] += record["cpu_ara_valid"] and record["cpu_ara_ready"]
            counters["cpu_ara_wait"] += record["cpu_ara_valid"] and not record["cpu_ara_ready"]
            counters["sequencer_accept"] += record["sequencer_valid"] and record["sequencer_ready"]
            counters["sequencer_wait"] += record["sequencer_valid"] and not record["sequencer_ready"]
            counters["engine_arbitration_wait"] += record["engine_req"] and not record["engine_gnt"]
            counters["engine_writes"] += record["engine_gnt"] and record["engine_we"]
            counters["engine_reads"] += record["engine_gnt"] and not record["engine_we"]
            counters["read_exchange_overlap"] += record["engine_gnt"] and not record["engine_we"] and record["pvu_valid"] and record["pvu_ready"]
            counters["pvu_input_wait"] += record["pvu_valid"] and not record["pvu_ready"]
            if record["pvu_valid"] and record["pvu_ready"]:
                counters[f"pvu_issue_{phase}"] += 1
                if first_issue is None:
                    first_issue = cycle - start
            if record["pvu_out"]:
                counters[f"pvu_retire_{phase}"] += 1
                last_pvu_result = cycle - start
            if record["ara_busy"]:
                vrf = record["vrf_read_lanes"] or record["vrf_write_lanes"]
                resources = (("rvv_read", record["rvv_r"]), ("vrf", vrf),
                             ("mfpu_input", record["mfpu_consume_lanes"]))
                activity = "+".join(name for name, active in resources if active)
                activities[activity or "other_busy"] += 1
            else:
                activities["ara_idle"] += 1
    assert previous == end - 1
    assert sum(phases.values()) == sum(activities.values()) == end - start
    return {"counters": dict(counters), "dfpvu_phase_cycles": dict(phases),
            "ara_cycle_activity": dict(activities), "first_pvu_issue": first_issue,
            "last_pvu_retire": last_pvu_result}


def simulate(binary, label, case):
    cohort, archive, manifest = case
    name = manifest["name"]
    local = (FROZEN if archive else HERE) / "local"
    if cohort != "main" or not archive:
        local /= cohort
    elf = local / (name + ".elf")
    assert sha(elf) == manifest["sha256"]
    work = HERE / "local" / "runs" / label / f"{cohort}-{name}"
    work.mkdir(parents=True)
    argv = [str(binary), "-c", "1000000", "-l", f"ram,{elf},elf"]
    log = HERE / "logs" / f"{label}-{cohort}-{name}.txt"
    exit_code = run(argv, log, work, 300)
    text = log.read_text()
    match = RESULT.search(text)
    record = {"cohort": cohort, "name": name, "exit_code": exit_code,
              "log": str(log.relative_to(HERE)), "elf_sha256": sha(elf), "log_sha256": sha(log)}
    destination = log.with_suffix(".json")
    if not match:
        record.update({"verified": False, "failure": "No arithmetic result",
                       "tohost": re.findall(r"FAILED \*\*\* \(tohost = (\d+)\)", text)})
        destination.write_text(json.dumps(record, indent=2) + "\n")
        assert not archive, log
        print(cohort, name, record["failure"], record["tohost"], flush=True)
        return record
    cycles, vl, vlen_bytes, mismatches, checksum = map(int, match.groups())
    verified = exit_code == 0 and "SUCCESS" in text and (
        vl, vlen_bytes, mismatches, checksum) == (manifest["vl"], 512, 0, manifest["expected_checksum"])
    trace = work / "trace_hart_0.dasm"
    start, end, start_pc, end_pc, retired = window(trace)
    assert cycles == end - start
    record.update({"verified": verified, "cycles": cycles, "vl": vl,
                   "VLEN_bits": 8 * vlen_bytes, "mismatches": mismatches, "checksum": checksum,
                   "csr_commit_window": [start, end], "csr_pcs": [hex(start_pc), hex(end_pc)],
                   "retired_instructions": retired, "trace_sha256": sha(trace)})
    events = work / "events.csv"
    if events.is_file():
        record.update(summarize(events, start, end))
        record["events_sha256"] = sha(events)
        rows, reduction = SHAPES[cohort]
        counts = record["counters"]
        if name == "dfpvu":
            assert counts["pvu_issue_mac_tile"] == rows * reduction // 4
            assert counts["pvu_issue_load_vector"] == reduction // 4
            assert counts["pvu_issue_load_tile"] == rows * reduction // 4
            assert counts["pvu_issue_encode_result"] == counts["engine_writes"] == rows // 4
            assert counts["engine_reads"] == (1 + rows) * reduction // 4
        else:
            assert counts["engine_reads"] == 0 and counts["engine_writes"] == 0
    destination.write_text(json.dumps(record, indent=2) + "\n")
    assert verified or not archive, log
    print(cohort, name, cycles, checksum, verified, flush=True)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--binary", required=True)
    parser.add_argument("--cohort", choices=SHAPES, nargs="+", default=list(SHAPES))
    parser.add_argument("--name", nargs="+")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    assert Path(args.binary).name == args.binary
    base = FROZEN if args.binary in ("stream", "obj") else HERE
    binary = base / "local" / args.binary / "Vara_tb_verilator"
    assert binary.is_file(), binary
    (HERE / "logs").mkdir(exist_ok=True)
    cases = []
    for cohort in args.cohort:
        prefix = "" if cohort == "main" else f"{cohort}-"
        for archive, path in [(True, FROZEN / f"{prefix}elf-manifest.json"),
                              (False, HERE / f"{cohort}-baselines.json")]:
            for manifest in json.loads(path.read_text()):
                if args.name is None or manifest["name"] in args.name:
                    cases.append((cohort, archive, manifest))
    assert cases
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        results = list(pool.map(lambda case: simulate(binary, args.tag, case), cases))
    (HERE / f"{args.tag}-results.json").write_text(
        json.dumps({"binary_sha256": sha(binary), "results": results}, indent=2) + "\n")


if __name__ == "__main__":
    main()
