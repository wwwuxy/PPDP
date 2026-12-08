#!/usr/bin/env python3
"""Replay verified arithmetic activity at additional memory service rates."""
from concurrent.futures import ThreadPoolExecutor
import json
import subprocess
import sys

from build import HERE, sha


LABEL = "qwen3-0.6b-mlp-down_proj-32x256-t32"
PPA = HERE / "ppa"
SIM = HERE / "local/trace/Vcompare_top"
PATH = HERE / "local/energy-sweep"
ARMS = {"p16": "posit", "fp16": "ieee", "fp32": "ieee"}


def capture(interval, arm):
    fixture = HERE / "local/fixtures" / LABEL / (arm + ".bin")
    prefix = PATH / f"{arm}-interval{interval}"
    capture_result = subprocess.run([SIM, fixture, str(interval), "12", "1", prefix],
                                    check=True, capture_output=True, text=True, timeout=90)
    counts = json.loads(capture_result.stdout)
    assert counts["mismatches"] == 0
    runs = [(ARMS[arm], "mac")] + ([("exchange", "exchange")] if arm == "p16" else [])
    energy = {}
    for block, signal in runs:
        name = f"bandwidth-{arm}-{interval}-{signal}"
        argv = [sys.executable, PPA / "activity.py", block, name, "--stage", "grt-hold",
                "--capture", f"{prefix}-{signal}.txt"]
        report_log = HERE / f"energy-{arm}-{interval}-{signal}.log"
        with report_log.open("x") as stream:
            subprocess.run(argv, cwd=PPA, stdout=stream, stderr=subprocess.STDOUT, check=True,
                           timeout=360)
        report = PPA / f"{block}-grt-hold-{name}-zero.json"
        result = json.loads(report.read_text())
        assert result["simulation"]["cycles"] == counts["cycles"]
        assert result["simulation"]["mismatches"] == 0
        power = result["power_w"]["Total"]
        scale = counts["cycles"] * 20_000
        energy[signal] = {"total_pj": power["total"] * scale,
                          "dynamic_pj": (power["internal"] + power["switching"]) * scale,
                          "report": str(report.relative_to(HERE)), "report_sha256": sha(report)}
    return {"arm": arm, "interval": interval, "cycles": counts["cycles"],
            "weight_read_beats": counts["weight_reads"], "blocks": energy,
            "total_pj": sum(block["total_pj"] for block in energy.values()),
            "dynamic_pj": sum(block["dynamic_pj"] for block in energy.values())}


def main():
    PATH.mkdir(parents=True, exist_ok=True)
    cases = [(interval, arm) for interval in (1, 2, 8) for arm in ARMS]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda pair: capture(*pair), cases))
    baseline = PPA / "summary.json"
    stage = json.loads(baseline.read_text())["stage"]["grt-hold"]
    results += [dict(stage["arms"][arm], arm=arm, interval=4) for arm in ARMS]
    points = []
    for interval in sorted({row["interval"] for row in results}):
        p16, fp16, fp32 = (next(r for r in results if (r["interval"], r["arm"]) == (interval, arm))
                          for arm in ARMS)
        assert fp32["weight_read_beats"] == 2 * p16["weight_read_beats"]
        threshold = (p16["total_pj"] - fp32["total_pj"]) / p16["weight_read_beats"]
        points.append({"interval": interval, "p16_minus_fp16_pj": p16["total_pj"] - fp16["total_pj"],
                       "p16_vs_fp32_pj_per_avoided_read": threshold})
    (HERE / "energy-sweep.json").write_text(json.dumps(
        {"clock_ns": 20, "read_latency": 12, "stage": "grt-hold",
         "base_summary_sha256": sha(baseline), "results": results, "crossover": points}, indent=2) + "\n")
    print(json.dumps(points, indent=2))


if __name__ == "__main__":
    main()
