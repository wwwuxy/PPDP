#!/usr/bin/env python3
"""Run extra operand distributions and an in-flight request cap on one RTL binary."""
import argparse
import csv
import hashlib
import itertools
import json
from pathlib import Path
import subprocess


OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
PREVIOUS = ROOT / "results/review_supplement_20261202"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", default="followup-gemm-build",
                        choices=("followup-gemm-build", "followup-final-gemm"))
    args = parser.parse_args()
    destination = OUT if args.phase == "followup-gemm-build" else OUT / "production_gemm"
    destination.mkdir(exist_ok=True)
    index = json.loads((PREVIOUS / f"{args.phase}-runs.json").read_text())
    base = next(row for row in index if row["case"] == "TAIL_K1")
    binary = PREVIOUS / "local" / args.phase / "binaries/TAIL_K1"
    assert base["exit_code"] == 0 and sha(binary) == base["binary_sha256"]
    shapes = [(4, 4, k) for k in (1, 2, 3, 4, 5, 1024, 8192)] + [(8, 8, 63), (8, 8, 65)]
    sweep = [("distribution", distribution, seed, shape, None)
             for distribution, seed, shape in itertools.product(
                 ("near-unit", "raw"), (1, 20261203, 842421), shapes)]
    sweep += [("scheduler", "near-unit", 20261203, shape, cap)
              for shape, cap in itertools.product(
                  ((4, 4, 65), (16, 16, 64), (1, 8, 256), (1, 1, 256)), (1, 2, 4, 6, None))]
    logs = destination / "gemm"
    logs.mkdir(exist_ok=True)
    rows = []
    for i, (experiment, distribution, seed, shape, cap) in enumerate(sweep):
        command = [str(binary), "--distribution", distribution, "--seed", str(seed),
                   "--shape", *map(str, shape)]
        if cap is not None:
            command.extend(("--max-inflight", str(cap)))
        log = logs / f"case-{i:03}.txt"
        with log.open("x") as stream:
            stream.write(json.dumps(command) + "\n")
            stream.flush()
            proc = subprocess.run(command, cwd=ROOT, stdout=stream,
                                  stderr=subprocess.STDOUT, timeout=120)
        lines = log.read_text().splitlines()
        for j, line in enumerate(lines):
            if line.startswith("M,N,K,seed,"):
                metrics = next(csv.DictReader(lines[j:j+2]))
                break
        else:
            metrics = {}
        if metrics:
            m, n, k = shape
            assert int(metrics["requests"]) == m * n * ((k + 3) // 4)
            assert int(metrics["valid_mac_terms"]) == m * n * k
        rows.append({"experiment": experiment, "distribution": distribution,
                     "max_inflight": cap if cap is not None else "default",
                     "exit_code": proc.returncode, "log": str(log.relative_to(destination)),
                     "log_sha256": sha(log), **metrics})
    with (destination / "gemm-results.csv").open("x", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(dict.fromkeys(
            name for row in rows for name in row)))
        writer.writeheader()
        writer.writerows(rows)
    interleaving = []
    for shape in dict.fromkeys(job[3] for job in sweep if job[0] == "scheduler"):
        matching = [row for row in rows if row["experiment"] == "scheduler"
                    and row.get("M") and tuple(int(row[k]) for k in ("M", "N", "K")) == shape]
        assert len(matching) == 5
        interleaving.append({"shape": shape, "cycles_by_cap": {
            str(row["max_inflight"]): int(row["cycles"]) for row in matching}})
    record = {"binary_sha256": sha(binary), "rtl_sha256": base["rtl_sha256"],
              "reference_manifest_sha256": base["reference_manifest_sha256"],
              "cases": len(rows), "nonzero_exits": sum(row["exit_code"] != 0 for row in rows),
              "elements_checked": sum(int(r["M"])*int(r["N"]) for r in rows if r.get("M")),
              "terms": sum(int(r["valid_mac_terms"]) for r in rows if r.get("valid_mac_terms")),
              "interleaving": interleaving}
    (destination / "gemm-summary.json").write_text(json.dumps(record, indent=2) + "\n")
    print(json.dumps(record, indent=2))
    if record["nonzero_exits"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
