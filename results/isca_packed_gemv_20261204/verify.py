#!/usr/bin/env python3
"""Reconcile RTL, model-task, and power evidence for the packed GEMV study."""
import argparse
import csv
from functools import cache
import json
import math

from build import HERE, ROOT, sha

digest = cache(sha)


def load(path):
    return json.loads(path.read_text())


def cohort(directory):
    result = []
    for row in csv.DictReader((directory / "cycles.csv").open()):
        for key in ("m", "k", "token", "cycles", "interval", "memory_latency", "streaming", "weight_bytes",
                    "weight_reads", "vector_reads", "writes", "mac_groups", "exchange_groups", "mismatches"):
            row[key] = int(row[key])
        assert row["mismatches"] == 0 and row["mac_groups"] * 4 == row["m"] * row["k"]
        assert row["weight_reads"] * 16 == row["weight_bytes"]
        log_key = "-".join(str(row[key]) for key in
                           ("label", "arm", "interval", "memory_latency", "streaming"))
        log = directory / "logs" / (log_key + ".log")
        assert sha(log) == row["log_sha256"]
        log_data = json.loads(log.read_text())
        assert all(log_data[key] == row[key] for key in ("cycles", "mac_groups", "mismatches", "weight_reads"))
        result.append(row)
    return result


def pick(rows, arm, interval, streaming=1, latency=12):
    row, = (r for r in rows if (r["arm"], r["interval"], r["streaming"], r["memory_latency"]) ==
            (arm, interval, streaming, latency))
    return row


def check_soc():
    folder = HERE / "soc"
    soc_outputs = 0
    n = 0
    for name in ("small", "full-reduction", "grant4"):
        for row in load(folder / f"{name}-results.json"):
            assert row["verified"] and row["exit_code"] == 0
            counts = row["counters"]
            assert counts["mismatches"] == 0 and counts["cycles"] > counts["engine_cycles"]
            assert counts["weight_beats"] * 16 == row["weight_bytes"]
            assert counts["mac_events"] * 4 == row["m"] * row["k"]
            assert sha(folder / row["log"]) == row["log_sha256"]
            soc_outputs += row["m"]
            n += 1
    assert n == 34
    return n, soc_outputs


def check_int8():
    directory = HERE / "int8"
    n = 0
    outputs = 0
    for name in ("tiles", "tilesL12", "full"):
        with (directory / f"{name}.csv").open() as stream:
            for row in csv.DictReader(stream):
                beats = int(row["weight_reads"])
                assert row["mismatches"] == "0" and beats * 16 == int(row["weight_bytes"])
                assert sha(directory / row["log"]) == row["log_sha256"]
                if row["arm"] == "int8-pow2":
                    assert int(row["scale_reads"]) == int(row["m"]) // 8
                outputs += int(row["m"])
                n += 1
    assert n == 60
    return n, outputs


def check_routed_engine(rows):
    timing = load(HERE / "engine-routed-k256.json")
    assert {r["variant"] for r in timing} == {"posit", "ieee"}
    for row in timing:
        assert row["connected"] and row["drc"] == row["antenna"] == 0
        assert row["setup_wns_ns"] > 0 and row["hold_wns_ns"] > 0
        for path, expected in row["sha256"].items():
            assert digest(ROOT / path) == expected
    power = []
    for interval in (1, 2, 4):
        name = "engine-power-k256" if interval == 4 else f"engine-power-k256-interval{interval}"
        file = HERE / f"{name}.json"
        result = load(file)
        assert result["clock_ns"] == 20 and result["periodic_interval"] == interval
        assert len(result["arms"]) == 5
        for arm in result["arms"]:
            cell = pick(rows, arm["arm"], interval)
            assert arm["pin_coverage"] > 0.995
            for key, value in arm["counters"].items():
                if key in ("cycles", "weight_reads", "mac_groups", "mismatches"):
                    assert value == cell[key]
            for path, expected in arm["sha256"].items():
                assert digest(ROOT / path) == expected
            energy_pj = arm["power_w"]["total"] * arm["counters"]["cycles"] * 20_000
            assert math.isclose(energy_pj, arm["total_pj"])
        power.append({"interval": interval, "sha256": digest(file),
                      "read_break_even_pj": result["p16_fp32_break_even_read_pj"],
                      "energy_nj": {arm["arm"]: arm["total_pj"] / 1000 for arm in result["arms"]}})
    return power


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--power-stage", default="grt-hold")
    args = parser.parse_args()
    groups = {name: cohort(HERE / name) for name in ("packed_sweep", "full_projection", "qwen_layer0")}
    assert [len(g) for g in groups.values()] == [420, 24, 48]
    assert len({row["projection"] for row in groups["qwen_layer0"]}) == 6
    soc_cases, soc_outputs = check_soc()
    int8_cases, int8_outputs = check_int8()
    for name in ("qwen3", "gpt2"):
        path = HERE / f"task-{name}"
        report, manifest = load(path / "summary.json"), load(path / "manifest.json")
        assert sha(path / "summary.json") == manifest["summary_sha256"]
        assert len(report) == 7 and all(r["labels"] == 248 for r in report)
        for row in report:
            tokens = list(csv.DictReader((path / f'{row["variant"]}-tokens.csv').open()))
            assert len(tokens) == row["labels"]
            assert sum(t["target"] == t["prediction"] for t in tokens) == row["correct"]
        lowbit = HERE / f"task-{name}-pow2/summary.json"
        assert sha(lowbit) == load(lowbit.with_name("manifest.json"))["summary_sha256"]
        ordered, quantized = load(lowbit)
        assert ordered["variant"] == "fp32" and quantized["variant"] == "int8pow2"
        assert ordered["mean_nll"] == next(row["mean_nll"] for row in report if row["variant"] == "fp32")
    for label in {row["label"] for row in groups["packed_sweep"]}:
        rows = [r for r in groups["packed_sweep"] if r["label"] == label]
        for arm in ("p16", "fp16", "bf16"):
            for interval in (1, 2, 4, 8, 16):
                packed, expanded = (pick(rows, name, interval) for name in (arm, arm + "-expanded"))
                assert packed["weight_bytes"] * 2 == expanded["weight_bytes"]
                assert packed["nrmse"] == expanded["nrmse"]
                assert packed["mac_groups"] == expanded["mac_groups"]
    key = "qwen3-0.6b-mlp-down_proj-32x3072-t32"
    qwen = [r for r in groups["packed_sweep"] if r["label"] == key]
    example = [
        {**{arm: pick(qwen, arm, interval)["cycles"]
            for arm in ("p16", "p16-expanded", "fp16", "bf16", "fp32")},
         "interval": interval, "p16_fill_drain": pick(qwen, "p16", interval, streaming=0)["cycles"]}
        for interval in (1, 2, 4, 8, 16)]
    ppa = load(HERE / "ppa/summary.json")["stage"][args.power_stage]
    energy = ppa["arms"]
    sample = [r for r in groups["packed_sweep"] if r["m"] == 32 and r["k"] == 256]
    routed_power = check_routed_engine(sample)
    for arm in energy:
        hardware = pick(sample, arm, 4)
        assert hardware["cycles"] == energy[arm]["cycles"]
        assert hardware["weight_reads"] == energy[arm]["weight_read_beats"]
    p16, fp32 = energy["p16"], energy["fp32"]
    threshold = {key: (p16[key] - fp32[key]) / (fp32["weight_read_beats"] - p16["weight_read_beats"])
                 for key in ("total_pj", "dynamic_pj")}
    summary = {
        "rtl_cases": {name: len(group) for name, group in groups.items()},
        "output_words": sum(r["m"] for group in groups.values() for r in group),
        "cva6_firmware_cases": soc_cases,
        "cva6_output_words": soc_outputs,
        "int8_rtl_cases": int8_cases,
        "int8_output_words": int8_outputs,
        "qwen32x3072": example,
        "power_stage": args.power_stage,
        "routed_engine_power": routed_power,
        "p16_vs_fp32_pj_per_additional_128bit_weight_beat": threshold,
        "scope": "verified matched-endpoint arithmetic and exchange power plus a parametric per-beat term",
        "files_sha256": {str(path.relative_to(HERE)): sha(path)
                         for path in [*(HERE / name / "cycles.csv" for name in groups),
                                      HERE / "ppa/summary.json", HERE / "task-qwen3/summary.json",
                                      HERE / "task-gpt2/summary.json"]},
    }
    (HERE / "verification.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
