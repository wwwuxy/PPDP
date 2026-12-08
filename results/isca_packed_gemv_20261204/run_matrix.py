#!/usr/bin/env python3
"""Compare verified packed and expanded RTL paths at common memory service rates."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import json
import subprocess

from build import HERE, ROOT, sha
from fixtures import ARMS


def one(test, binary, dest):
    cohort, arm, interval, latency, mode = test
    fixture = HERE / arm["path"]
    label = f'{cohort["label"]}-{arm["arm"]}-{interval}-{latency}-{mode}'
    assert sha(fixture) == arm["sha256"]
    proc = subprocess.run([binary, fixture, str(interval), str(latency), str(mode)], cwd=HERE,
                          capture_output=True, text=True, timeout=320)
    log = dest / "logs" / (label + ".log")
    log.write_text(proc.stdout + proc.stderr)
    proc.check_returncode()
    values = json.loads(proc.stdout)
    assert values["mismatches"] == 0
    for output, item in (("weight_reads", "weight_bytes"), ("vector_reads", "activation_bytes"),
                         ("writes", "output_bytes")):
        assert values[output] * 16 == arm[item]
    assert values["cycles"] == values["vector_cycles"] + values["weight_cycles"] + values["write_cycles"]
    assert values["mac_groups"] * 4 == cohort["m"] * cohort["k"]
    if not mode:
        assert values["overlap_cycles"] == 0
    row = {"label": cohort["label"], "model": cohort["model"], "projection": cohort["projection"],
           "token": cohort["token"], "m": cohort["m"], "k": cohort["k"],
           "full_projection": cohort["full_projection"],
           "arm": arm["arm"], "weight_nrmse": arm["weight_nrmse"], "nrmse": arm["nrmse"],
           "weight_bytes": arm["weight_bytes"], **values, "log_sha256": sha(log)}
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohorts", nargs="+")
    parser.add_argument("--tag", required=True)
    parser.add_argument("--arm", nargs="+", choices=ARMS, default=ARMS)
    parser.add_argument("--interval", nargs="+", type=int, default=(1, 2, 4, 8, 16))
    parser.add_argument("--latency", nargs="+", type=int, default=(1,))
    parser.add_argument("--mode", nargs="+", type=int, choices=(0, 1), default=(1, 0))
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--simulator", default="obj")
    args = parser.parse_args()
    assert all(HERE.joinpath(n).parent == HERE and n not in ("", ".", "..")
               for n in (args.tag, args.simulator, *args.cohorts))
    binary = HERE / "local" / args.simulator / "Vcompare_top"
    build_name = "build.json" if args.simulator == "obj" else f"build-{args.simulator}.json"
    build_record = json.loads((HERE / build_name).read_text())
    assert sha(binary) == build_record["binary_sha256"]
    dest = HERE / args.tag
    (dest / "logs").mkdir(parents=True, exist_ok=False)
    inputs = []
    for label in args.cohorts:
        path = HERE / "local/fixtures" / label / "manifest.json"
        cohort = json.loads(path.read_text())
        for source, digest in cohort["sha256"].items():
            assert sha(ROOT / source) == digest
        (dest / (label + ".json")).write_text(path.read_text())
        inputs += [(cohort, arm, rate, latency, mode)
                   for arm in cohort["arms"] if arm["arm"] in args.arm
                   for rate in args.interval for latency in args.latency for mode in args.mode]
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        rows = list(pool.map(lambda case: one(case, binary, dest), inputs))
    assert rows
    with (dest / "cycles.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} bit-exact cases in {dest.name}")


if __name__ == "__main__":
    main()
