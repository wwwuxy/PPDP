#!/usr/bin/env python3
"""Verify the instrumented replays and compute wall-time break-even values."""
import argparse
import csv
import json
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
FROZEN = HERE.parents[1] / "review_system_20261203"
sys.path.insert(0, str(FROZEN))
from experiment import SHAPES, sha  # noqa: E402


def read_json(path):
    return json.loads(path.read_text())


def main(tags, build_label):
    original = read_json(FROZEN / "system-verification.json")
    assert original["verified"]
    assert Path(build_label).name == build_label
    binary = HERE / "local" / build_label / "Vara_tb_verilator"
    build = read_json(HERE / f"{build_label}-build.json")
    assert sha(binary) == build["executable_sha256"]
    assert sha(HERE / "profile.svh") == build["monitor_sha256"]
    records = {}
    for tag in tags:
        data = read_json(HERE / (tag + "-results.json"))
        assert data["binary_sha256"] == build["executable_sha256"]
        for record in data["results"]:
            assert sha(HERE / record["log"]) == record["log_sha256"]
            key = record["cohort"], record["name"]
            assert key not in records
            records[key] = record
            if "events_sha256" not in record:
                assert not record["verified"]
                continue
            work = HERE / "local/runs" / tag / "-".join(key)
            assert sha(work / "events.csv") == record["events_sha256"]
            assert sha(work / "trace_hart_0.dasm") == record["trace_sha256"]
            assert record["cycles"] == sum(record["dfpvu_phase_cycles"].values())
    comparisons = []
    for cohort, (m, k) in sorted(SHAPES.items(), key=lambda item: item[1]):
        original_row = next(row for row in original["gemv"] if (row["M"], row["K"]) == (m, k))
        dfpvu = records[cohort, "dfpvu"]
        old = records[cohort, "ara-vl128-unordered"]
        assert (dfpvu["cycles"], old["cycles"]) == (
            original_row["dfpvu_cycles"], original_row["ara_cycles"])
        assert dfpvu["verified"] and old["verified"]
        candidates = [r for (shape, name), r in records.items() if shape == cohort and
                      name.startswith("ara-") and r["verified"]]
        best = min(candidates, key=lambda r: r["cycles"])
        assert all(r["checksum"] == dfpvu["checksum"] for r in candidates)
        ratio = best["cycles"] / dfpvu["cycles"]
        comparisons.append({"cohort": cohort, "M": m, "K": k,
                            "selected_baseline": best["name"], "ara_vl": best["vl"],
                            "fp32_bits_checked_per_kernel": m,
                            "ara_old_cycles": old["cycles"], "ara_cycles": best["cycles"],
                            "dfpvu_cycles": dfpvu["cycles"], "cycle_speedup": ratio,
                            "required_f_dfpvu_over_f_ara_for_equal_time": 1 / ratio,
                            "ara_us_at_assumed_45ns": round(best["cycles"] * .045, 3),
                            "dfpvu_us_at_assumed_45ns": round(dfpvu["cycles"] * .045, 3)})
    with (HERE / "system-comparison.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(comparisons[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(comparisons)
    (HERE / "verification.json").write_text(json.dumps(
        {"verified": True, "source_runs": {t: sha(HERE / (t + "-results.json")) for t in tags},
         "gemv": comparisons, "runs": list(records.values())}, indent=2) + "\n")
    for row in comparisons:
        print(f"{row['M']}x{row['K']} {row['selected_baseline']}: "
              f"{row['ara_cycles']}/{row['dfpvu_cycles']} = {row['cycle_speedup']:.4f}x")
    print(len(records), "total trials,", sum(r["verified"] for r in records.values()), "eligible")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", default="profile-csv")
    parser.add_argument("tags", nargs="+")
    args = parser.parse_args()
    main(args.tags, args.binary)
