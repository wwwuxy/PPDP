#!/usr/bin/env python3
"""Verify power provenance and attach the common SRAM component to measured traffic."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re

OUT = Path(__file__).resolve().parent
HERE = OUT.parents[2]
ROOT = HERE.parents[2]
ARMS = ("p16", "fp16", "bf16", "int8pow2", "fp32")
MODELS = ("gpt2", "qwen3")
TRAFFIC = ("weight_reads", "scale_reads", "vector_reads", "writes", "cycles")
SRAM = HERE / "followup/sram-power.json"
PREVIOUS = HERE / "followup/power-cross-tile-placement-rc/engine-power-k256.json"
BASE_PHYSICAL = HERE / "engine-grt-k256-cross-tile.json"


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def hashes(paths):
    return {str(path.relative_to(ROOT)): sha(path) for path in paths}


def load(path):
    return json.loads(path.read_text())


def validate_hashes(data):
    for name, digest in data.items():
        assert sha(ROOT / name) == digest, name


def access_energy(counters, pJ_per_access):
    reads = counters["weight_reads"] + counters["vector_reads"]
    writes = counters["writes"]
    return {"reads": reads, "writes": writes, "accepted_accesses": reads + writes,
            "model_pj": (reads + writes) * pJ_per_access}


def placement_details():
    place_log = OUT / "engine-int8-place.log"
    text = place_log.read_text()
    local = OUT / "local/int8"
    files = [place_log, OUT / "engine-int8-map.log", OUT / "engine-int8-map-compat.log",
             HERE / "ppa/place.tcl", HERE / "int8/build-followup.json",
             local / "map.ys", local / "map-compat.ys", local / "packed_gemv.sv",
             local / "netlist.v", local / "stat.json", local / "grt.v", local / "grt.odb"]
    private_source = HERE / "int8/local/followup-source/packed_gemv.sv"
    assert sha(private_source) == sha(local / "packed_gemv.sv")
    mapped = load(local / "stat.json")["design"]
    int8 = {"variant": "int8", "max_k": 256, "fifo_depth": 32, "batch": 1,
            "prefetch_tiles": False, "interleave_chains": True, "clock_period_ns": 20,
            "slang_compatibility": "--allow-use-before-declare",
            "mapped_area_um2": mapped["area"], "mapped_cells": mapped["num_cells"],
            "area_um2": int(re.search(r"Design area (\d+) um\^2", text)[1]),
            "setup_wns_ns": float(re.search(r"^worst slack max ([-\d.]+)", text, re.M)[1]),
            "hold_wns_ns": float(re.search(r"^worst slack min ([-\d.]+)", text, re.M)[1]),
            "electrical_violations": text.count("(VIOLATED)"),
            "parasitics": "global route estimated",
            "sha256": hashes([private_source, *files])}
    other = load(BASE_PHYSICAL)
    for row in other:
        validate_hashes(row["sha256"])
    return other + [int8]


def short_results(sram_pj):
    bf16 = OUT / "bf16-calibration.json"
    gpt2 = OUT / "gpt2-standard-calibration.json"
    int8 = OUT / "int8-calibration.json"
    by_model = {model: {} for model in MODELS}
    for source in (PREVIOUS, bf16, gpt2, int8):
        data = load(source)
        assert (data["clock_ns"], data["return_latency"], data["periodic_interval"],
                data["parasitics"]) == (20, 12, 4, "placement-rc")
        for row in data["arms"]:
            model = ("qwen3" if row.get("model", "qwen3").startswith("qwen3") else "gpt2")
            arm = row["arm"].replace("int8", "int8pow2")
            assert arm in ARMS and arm not in by_model[model]
            validate_hashes(row["sha256"])
            counters = row["counters"]
            cycles = counters["cycles"]
            assert (counters["interval"], counters["memory_latency"], counters["streaming"]) == (4, 12, 1)
            assert counters["mac_groups"] == 32 * 256 // 4 and counters["mismatches"] == 0
            assert (counters["vector_reads"], counters["writes"]) == (64, 8)
            assert counters.get("scale_reads", 0) == (4 if arm == "int8pow2" else 0)
            assert counters["weight_reads"] == {"int8pow2": 516, "fp32": 2048}.get(arm, 1024)
            assert row["annotation"]["duration_ps"] == cycles * 20_000
            assert row["pin_coverage"] > 0.995
            assert math.isclose(row["power_w"]["total"] * cycles * 20_000, row["total_pj"])
            by_model[model][arm] = {"arm": arm, "endpoint": row["endpoint"], "counters": counters,
                                    "power_w": row["power_w"], "engine_pj": row["total_pj"],
                                    "pin_coverage": row["pin_coverage"],
                                    "sram_clock_internal": access_energy(counters, sram_pj),
                                    "calibration": hashes([source])}
    return {model: {arm: rows[arm] for arm in ARMS} for model, rows in by_model.items()}


def long_results(short, sram_pj):
    models = {}
    int8_calibration = load(OUT / "int8-calibration.json")["arms"]
    for model in MODELS:
        source = OUT.parent / f"layer-{model}/results.json"
        data = load(source)
        assert data["model"] == model
        assert (data["batch"], data["interval"], data["latency"], data["streaming"]) == (1, 4, 12, 1)
        trace, = [row for row in int8_calibration if row["model"].startswith(model)]
        metadata_name, = [name for name in trace["sha256"] if Path(name).name == "metadata.json"]
        trace_metadata = load(ROOT / metadata_name)
        trace_prefix_matches = trace_metadata["input_token_ids"][:33] == data["tokens"][:33]
        rows = {}
        for run in data["runs"]:
            arm = run["arm"]
            assert run["scheduler"] == ("tile-local streaming" if arm == "int8pow2" else "cross-tile prefetch")
            projections = run["projections"]
            traffic = dict.fromkeys(TRAFFIC, 0)
            for projection in projections:
                primary, *checks = projection["simulations"]
                counters = primary["counters"]
                assert counters["weight_reads"] * 16 == projection["weight_bytes"]
                for record in (primary, *checks):
                    source_log = Path(record["log"]["path"])
                    assert sha(source_log) == record["log"]["sha256"]
                    assert load(source_log) == record["counters"]
                    assert record["counters"]["mismatches"] == 0
                    assert all(record["counters"].get(key, 0) == counters.get(key, 0)
                               for key in TRAFFIC if key != "cycles")
                for key in TRAFFIC:
                    traffic[key] += counters.get(key, 0)
            assert all(run["totals"][primary["tag"]][key] == value for key, value in traffic.items())
            factor = short[model][arm]["engine_pj"] / short[model][arm]["counters"]["cycles"]
            rows[arm] = {"model": model, "arm": arm,
                         "cycles": traffic["cycles"], "weight_bytes": traffic["weight_reads"] * 16,
                         "scheduler": run["scheduler"], "projections": len(projections),
                         "primary_rtl": primary["tag"], "traffic": traffic,
                         "calibration_prefix_token_ids_match_layer": trace_prefix_matches,
                         "engine_calibration_pj_per_cycle": factor,
                         "conditional_engine_pj": traffic["cycles"] * factor,
                         "sram_clock_internal": access_energy(traffic, sram_pj),
                         "layer_result": hashes([source])}
        models[model] = {arm: rows[arm] for arm in ARMS}
    return models


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--layer", action="store_true")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    sram = load(SRAM)
    validate_hashes(sram["sha256"])
    sram_pj = sram["clock_internal_pj_per_enabled_word"]
    short = short_results(sram_pj)
    if args.layer:
        result = {"scope": "All first-layer linear commands in the fixed cached-decode replay.",
                  "engine_scenario": "Per-model short-block average engine power held constant across projected cycles.",
                  "engine_scenario_excludes": ["longer-K activation storage and layout changes",
                                               "per-projection activity changes", "all host and nonlinear operations"],
                  "sram_calibration": hashes([SRAM]), "sram_pj_per_128_bit_access": sram_pj,
                  "first_layer": long_results(short, sram_pj)}
        output = OUT / "layer-energy.json"
    else:
        result = {"scope": "First 32 rows and 256 reduction terms of each archived token-32 MLP down projection.",
                  "batch": 1, "clock_ns": 20, "grant_interval_cycles": 4, "return_latency_cycles": 12,
                  "engine_stage": "Zero-delay gate activity on placed, clock-tree-inserted standard-cell designs using placement-estimated RC.",
                  "engine_excludes": ["external memory", "host", "glitch activity", "extracted interconnect RC"],
                  "scheduler": {"p16/fp16/bf16/fp32": "cross-tile prefetch", "int8pow2": "tile-local streaming"},
                  "sram_scope": "Clock-internal estimate for a 128-bit word on each accepted read or write, including INT8 metadata. Address/data switching, leakage, interconnect, and peripheral overhead excluded.",
                  "sram_calibration": hashes([SRAM]), "sram_pj_per_128_bit_access": sram_pj,
                  "placement": placement_details(), "short_block": short}
        output = OUT / "calibration-summary.json"
    if args.verify:
        assert load(output) == result, output
    else:
        with output.open("x") as stream:
            json.dump(result, stream, indent=2)
            stream.write("\n")
    print(f"{output.name}: verified {len(MODELS) * len(ARMS)} model/arm records")


if __name__ == "__main__":
    main()
