#!/usr/bin/env python3
"""Replay the same firmware and count actual SRAM handshakes inside the CSR window."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import json
import re

from build import HERE, sha, simulator_name
from measure import LOCAL, run

COMMIT = re.compile(r"\s*(\d+) 0x[0-9a-f]+ \w \(0x([0-9a-f]+)\) DASM")


def replay(job):
    endpoint, recorded, grant = job
    binary = LOCAL / simulator_name(grant, True, True) / "Vara_tb_verilator"
    elf = recorded["command"][-1].removeprefix("ram,").removesuffix(",elf")
    original = (HERE / recorded["log"]).read_text()
    model = recorded.get("label", recorded.get("fixture"))
    name = f"{endpoint}-{model}-{recorded.get('arm', 'rvv')}-shared{grant}"
    work = LOCAL / "traffic" / name
    work.mkdir(parents=True, exist_ok=True)
    log = HERE / "logs" / f"{name}-traffic.log"
    assert run([binary, "-c", "1000000", "-l", f"ram,{elf},elf"], work, log, 240) == 0
    result_line = "ARA cycles=" if endpoint == "ara" else "RESULT cycles="
    marker = next(line for line in original.splitlines() if line.startswith(result_line))
    assert marker in log.read_text().splitlines(), name
    active_window = []
    commit = work / "trace_hart_0.dasm"
    with commit.open() as stream:
        for line in stream:
            match = COMMIT.match(line)
            if match and int(match[2], 16) & 0xfffff07f == 0xc0002073:
                active_window.append(int(match[1]))
    start, stop = active_window
    count = dict(axi_reads=0, axi_writes=0, engine_reads=0, engine_writes=0, ara_busy_cycles=0)
    checked = 0
    traffic = work / "shared-traffic.csv"
    with traffic.open() as stream:
        for row in csv.DictReader(stream):
            if not start <= int(row["cycle"]) < stop:
                continue
            checked += 1
            count["ara_busy_cycles"] += int(row["ara_busy"])
            for port in ("axi", "engine"):
                if row[f"{port}_grant"] == "1":
                    key = "writes" if row[f"{port}_write"] == "1" else "reads"
                    count[f"{port}_{key}"] += 1
    assert checked == stop - start
    cycles = recorded["cycles"] if endpoint == "ara" else recorded["counters"]["cycles"]
    assert abs(checked - cycles) <= 2, (name, checked, cycles)
    if endpoint == "ara":
        assert count["engine_reads"] == count["engine_writes"] == 0
    else:
        counters = recorded["counters"]
        assert count["engine_reads"] == counters["weight_beats"] + counters["vector_beats"]
        assert count["engine_writes"] == counters["output_beats"]
    print(name, count, flush=True)
    return dict(endpoint=endpoint, fixture=model, arm=recorded.get("arm"), grant_interval=grant,
                cycles=cycles, m=recorded["m"], k=recorded["k"], port=count,
                profile_log_sha256=sha(log), raw_traffic_sha256=sha(traffic),
                raw_traffic=str(traffic.relative_to(HERE)), profile_log=str(log.relative_to(HERE)),
                profile_simulator_sha256=sha(binary))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=5)
    args = parser.parse_args()
    ara = json.loads((HERE / "ara-real.json").read_text())
    jobs = []
    for grant in (1, 4):
        for k in (256, 3072):
            best = min((r for r in ara if r["grant_interval"] == grant and r["k"] == k),
                       key=lambda r: r["cycles"])
            jobs.append(("ara", best, grant))
        packed = json.loads((HERE / f"shared-real-{grant}.json").read_text())
        jobs.extend(("packed", r, grant) for r in packed if r["arm"] in ("p16", "fp16", "fp32"))
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        rows = list(pool.map(replay, jobs))
    (HERE / "shared-traffic.json").write_text(json.dumps(rows, indent=2) + "\n")


if __name__ == "__main__":
    main()
