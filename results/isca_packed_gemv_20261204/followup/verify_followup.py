#!/usr/bin/env python3
"""Verify the follow-up artifacts and compute the matched comparisons."""
import json
import math
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from build import ROOT, sha  # noqa: E402
from quality_match import compare  # noqa: E402
from verify import cohort, pick  # noqa: E402


def read(path):
    return json.loads(path.read_text())


def sweep():
    arms = HERE.parent
    before = cohort(arms / "cross_tile_control")
    after = cohort(arms / "cross_tile_sweep")
    assert len(before) == len(after) == 1260
    fixed = ("label", "arm", "interval", "memory_latency", "streaming", "mac_groups",
             "exchange_groups", "weight_reads", "vector_reads", "writes")
    for base, test in zip(before, after, strict=True):
        assert all(base[field] == test[field] for field in fixed)
        assert int(base["next_tile_reads"]) == 0
        active = test["streaming"] and test["m"] > 8
        if not active:
            assert int(test["next_tile_reads"]) == 0 and base["cycles"] == test["cycles"]
    serial = cohort(arms / "serial_chain_sweep")
    assert len(serial) == 30
    main = []
    for k in (12, 256, 3072, 6912):
        for interval in (1, 4):
            def select(rows, arm, mode=1):
                return pick([r for r in rows if r["m"] == 32 and r["k"] == k], arm, interval, mode)

            r = select(after, "p16")
            main.append(dict(k=k, interval=interval, next_tile_reads=int(r["next_tile_reads"]),
                             next_tile_reads_with_mac=int(r["next_tile_reads_with_mac"]),
                             cross_tile=r["cycles"], tile_local=select(before, "p16")["cycles"],
                             fill_drain=select(before, "p16", 0)["cycles"],
                             same_value_expanded=select(before, "p16-expanded")["cycles"],
                             serial_chains=select(serial, "p16")["cycles"] if k in (256, 3072) else None))
    return dict(paired_rtl_runs=len(before) + len(after), serial_control_runs=len(serial),
                output_words=sum(r["m"] for r in before + after + serial), main=main)


def bit_exact_run(row):
    log = HERE / row["log"]
    assert sha(log) == row["log_sha256"]
    logged = read(log)
    for key in ("cycles", "weight_reads", "vector_reads", "writes", "mac_groups", "exchange_groups", "mismatches"):
        assert row[key] == logged[key]
    assert row["weight_reads"] * 16 == row["weight_bytes"]
    assert row["mismatches"] == 0
    assert row["vector_reads"] * 4 == row["batch"] * row["k"]
    assert row["writes"] * 4 == row["batch"] * row["m"]
    assert row["mac_groups"] * 4 == row["batch"] * row["m"] * row["k"]


def batch_and_decoders(gates):
    batch = read(HERE / "batch-sweep.json")
    assert len(batch) == 192
    weight_counts = {}
    for row in batch:
        bit_exact_run(row)
        key = row["k"], row["arm"]
        assert weight_counts.setdefault(key, row["weight_reads"]) == row["weight_reads"]
    refinement = read(HERE / "evaluation-refinement/batch-grants.json")
    originals = {(r["model"], r["k"], r["batch"], r["arm"]): r
                 for r in batch if r["interval"] == 4 and r["k"] in (3072, 6912)
                 and r["arm"] in ("p16", "fp32")}
    expected = {(*key, g) for key in originals for g in (3, 5, 6, 7)}
    actual = {(r["model"], r["k"], r["batch"], r["arm"], r["interval"]) for r in refinement}
    assert len(refinement) == len(expected) == 48 and actual == expected
    for row in refinement:
        bit_exact_run(row)
        base = originals[row["model"], row["k"], row["batch"], row["arm"]]
        assert row["m"] == base["m"] == 32
        assert row["memory_latency"] == base["memory_latency"] == 12
        assert row["streaming"] == base["streaming"] == 1
        assert row["fixture_sha256"] == base["fixture_sha256"]
        assert row["weight_bytes"] == base["weight_bytes"]
        assert row["nrmse"] == base["nrmse"]
        assert row["simulator_tag"] == f'batch{row["batch"]}'
        manifest = read(HERE.parent / f'build-{row["simulator_tag"]}.json')
        assert row["simulator_sha256"] == manifest["binary_sha256"]
        log = read(HERE / row["log"])
        assert row["interval"] == log["interval"] and row["memory_latency"] == log["memory_latency"]
    models = {}
    for model, count in (("gpt2", 4), ("qwen3", 7)):
        results = read(HERE / f"decoder-{model}/results.json")
        rows = [(r, (1, 4)) for r in results["runs"] if r["batch"] == 1]
        if model == "qwen3" and not any(r["arm"] == "fp32" for r, _ in rows):
            entry, = read(HERE / "decoder-qwen3-b1-fp32/results.json")["runs"]
            assert entry["batch"] == 1 and entry["arm"] == "fp32"
            rows.append((entry, (1, 4)))
        assert {r["arm"] for r, _ in rows} == {"p16", "fp16", "fp32"}
        if model == "gpt2":
            for arm in ("p16", "fp16", "fp32"):
                entry, = read(HERE / f"decoder-gpt2-b4-{arm}/results.json")["runs"]
                assert entry["batch"] == 4 and entry["arm"] == arm
                rows.append((entry, (4,)))
        model_rows = []
        for r, intervals in rows:
            for projection in r["projections"]:
                bit_exact_run(projection)
            assert len(r["projections"]) == len(intervals) * count
            for interval in intervals:
                runs = [p for p in r["projections"] if p["interval"] == interval]
                cycles = sum(p["cycles"] for p in runs)
                item = dict(arm=r["arm"], batch=r["batch"], interval=interval,
                            projection_cycles=cycles, modeled_projection_us_at_20ns=cycles * 0.02,
                            weight_bytes=sum(p["weight_bytes"] for p in runs),
                            predicted=r["predicted"], target=r["target"], ppl=r["perplexity"])
                tag = "cross-tile" if r["batch"] == 1 else f'batch{r["batch"]}'
                calibration = [g for g in gates if g["implementation"] == f"{tag}-placement-rc"
                               and g["interval"] == interval]
                if calibration:
                    entry = calibration[0]
                    coeff = entry["energy_pj"][r["arm"]] / entry["cycles"][r["arm"]]
                    item["scenario_engine_uj"] = cycles * coeff / 1_000_000
                    item["scenario_assumption"] = "K=256 post-CTS activity power held constant for the full-K linear replays"
                model_rows.append(item)
        models[model] = model_rows
    return dict(batch_runs=len(batch), refinement_runs=len(refinement),
                refinement_output_words=sum(r["m"] * r["batch"] for r in refinement),
                decoded_projections=models)


def gate_runs():
    evidence = []
    for folder in sorted(HERE.glob("power-*")):
        for path in sorted(folder.glob("engine-power-*.json")):
            payload = read(path)
            for arm in payload["arms"]:
                for file, digest in arm["sha256"].items():
                    assert sha(ROOT / file) == digest
                assert arm["pin_coverage"] > 0.995 and arm["counters"]["mismatches"] == 0
                energy = arm["counters"]["cycles"] * payload["clock_ns"] * 1000 * arm["power_w"]["total"]
                assert math.isclose(energy, arm["total_pj"])
            evidence.append(dict(implementation=folder.name.removeprefix("power-"), batch=payload["batch"],
                                 interval=payload["periodic_interval"], parasitics=payload["parasitics"],
                                 energy_pj={arm["arm"]: arm["total_pj"] for arm in payload["arms"]},
                                 cycles={arm["arm"]: arm["counters"]["cycles"] for arm in payload["arms"]},
                                 gate_cases=len(payload["arms"]), source=str(path.relative_to(HERE))))
    assert evidence
    return evidence


def system(gates):
    directory = HERE.parent / "soc"
    traces = read(directory / "shared-traffic.json")
    sram = read(HERE / "sram-power.json")
    for path, digest in sram["sha256"].items():
        assert sha(ROOT / path) == digest
    macro_pj = sram["clock_internal_pj_per_enabled_word"]
    assert len(traces) == 16
    for row in traces:
        assert sha(directory / row["raw_traffic"]) == row["raw_traffic_sha256"]
        assert sha(directory / row["profile_log"]) == row["profile_log_sha256"]
    by_arm = {(r["k"], r["grant_interval"], r["arm"]): r for r in traces}
    results = []
    for k in (256, 3072):
        for interval in (1, 4):
            ara = by_arm[k, interval, None]
            packed = by_arm[k, interval, "p16"]
            fp16 = by_arm[k, interval, "fp16"]
            fp32 = by_arm[k, interval, "fp32"]
            ratio = ara["cycles"] / packed["cycles"]
            ar, pa = ara["port"], packed["port"]
            read_saving = ar["axi_reads"] - pa["axi_reads"] - pa["engine_reads"]
            write_saving = ar["axi_writes"] - pa["axi_writes"] - pa["engine_writes"]
            item = dict(k=k, interval=interval, ara_cycles=ara["cycles"], p16_cycles=packed["cycles"],
                        shared_clock_speedup=ratio, equal_time_frequency_ratio=1 / ratio,
                        fp16_cycles=fp16["cycles"], fp32_cycles=fp32["cycles"],
                        p16_fp16_cycle_ratio=packed["cycles"] / fp16["cycles"],
                        accepted_sram_reads_saved=read_saving, accepted_sram_writes_saved=write_saving)
            if k == 256:
                calibration = [g for g in gates if g["implementation"] == "cross-tile" and g["interval"] == interval]
                if not calibration:
                    calibration = [g for g in gates if g["implementation"] == "cross-tile-placement-rc"
                                   and g["interval"] == interval]
                energy = calibration[0]["energy_pj"]["p16"]
                item.update(calibration_parasitics=calibration[0]["parasitics"],
                            model_clock_ns=20, calibrated_engine_pj=energy,
                            macro_clock_pj_per_accepted_access=macro_pj,
                            minimum_unmeasured_ara_minus_p16_host_nj_macro_clock=(
                                energy - (read_saving + write_saving) * macro_pj) / 1000,
                            minimum_unmeasured_ara_minus_p16_host_nj={p: (energy - (read_saving + write_saving) * p)/1000
                                                                     for p in (0, 50, 100, 200)})
            results.append(item)
    return results


if __name__ == "__main__":
    gates = gate_runs()
    findings = dict(quality=[compare("qwen3"), compare("gpt2")], rtl=sweep(),
                    gates=gates, system=system(gates), **batch_and_decoders(gates))
    print(json.dumps(findings, indent=2))
