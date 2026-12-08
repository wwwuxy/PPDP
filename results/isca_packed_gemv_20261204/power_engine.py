#!/usr/bin/env python3
"""Replay the packed engines at the verified routed boundary and estimate energy."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
import os
import re
import subprocess

from build import HERE, ROOT, sha
from map_engine import LIBERTY, OPENROAD, PLATFORM, YOSYS, run
from verify import cohort, pick

PRIOR = HERE.parent / "review_ara_ppa_20261204/area_power"
LOCAL = HERE / "local/engine-power"
LABEL = "qwen3-0.6b-mlp-down_proj-32x256-t32"
spec = importlib.util.spec_from_file_location("liberty_activity", PRIOR / "activity.py")
activity = importlib.util.module_from_spec(spec)
spec.loader.exec_module(activity)
activity.TOP = "packed_gemv"


def prepare(endpoint, reuse, tag, out, stage):
    work = HERE / "local/engine-map" / f"{endpoint}-k256-{tag}"
    netlist = "grt" if stage == "placement-rc" else "routed"
    if not reuse:
        script = (f"read_liberty -lib {LIBERTY}; read_verilog {netlist}.v; "
                  f"hierarchy -check -top packed_gemv; write_json {netlist}.json")
        run([YOSYS, "-Q", "-T", "-p", script], work, out / f"engine-{endpoint}-link.log", 120)
    module = json.loads((work / f"{netlist}.json").read_text())["modules"]["packed_gemv"]
    ports = {}
    for name, port in module["ports"].items():
        if len(port["bits"]) == 128:
            for lane in range(4):
                ports[name + str(lane)] = dict(port, bits=port["bits"][32*lane:32*(lane+1)])
        else:
            assert len(port["bits"]) <= 32
            ports[name] = port
    circuit = LOCAL / f"{endpoint}.circuit"
    if not reuse:
        activity.circuit_description(dict(module, ports=ports), circuit)
    assert circuit.is_file()
    return work, module, circuit


def measure(arm, endpoint, netlist, reference, interval, out, batch, stage):
    work, module, circuit = netlist
    fixture = (HERE / "local/fixtures" / LABEL / f"{arm}.bin" if batch == 1 else
               out.parent / "local/batch-fixtures" / f"qwen3-0.6b-k256-b{batch}-{arm}.bin")
    suffix = arm if interval == 4 else f"{arm}-interval{interval}"
    stats = LOCAL / f"{suffix}.activity"
    saif = LOCAL / f"{suffix}.saif.gz"
    sim_log = out / f"engine-{suffix}-gate.log"
    env = dict(os.environ, PACKED_GATE_CIRCUIT=str(circuit), PACKED_GATE_ACTIVITY=str(stats))
    result = subprocess.run([LOCAL / "simulate", fixture, str(interval), "12", "1"], cwd=HERE, env=env,
                            capture_output=True, text=True, timeout=480)
    sim_log.write_text(result.stdout + result.stderr)
    result.check_returncode()
    counters = json.loads(result.stdout)
    assert counters["mismatches"] == 0
    for key in ("cycles", "weight_reads", "vector_reads", "writes", "mac_groups", "exchange_groups"):
        assert int(reference[key]) == counters[key], (arm, key, reference[key], counters[key])
    annotation = activity.saif(module, stats, saif)
    assert annotation["duration_ps"] == counters["cycles"] * 20_000
    log = out / f"engine-{suffix}-power.log"
    environment = dict(os.environ, PPA_PLATFORM=str(PLATFORM), PPA_SAIF=str(saif))
    if stage == "placement-rc":
        tcl = HERE / "followup/power_placement.tcl"
        physical = [work / "grt.odb", work / "grt.v"]
    else:
        tcl = HERE / "power_engine.tcl"
        physical = [work / "routed.odb", work / "routed.spef", work / "routed.v"]
    run([OPENROAD, "-no_init", "-no_splash", "-exit", tcl], work, log, 150, environment)
    text = log.read_text()
    power = json.loads(text[text.rindex("\n{"):])["Total"]
    annotated = int(re.search(r"^\s*saif\s+(\d+)\s*$", text, re.M)[1])
    unannotated = int(re.search(r"^\s*unannotated\s+(\d+)\s*$", text, re.M)[1])
    assert annotated == annotation["known_pins_emitted"] and annotated / (annotated + unannotated) > 0.995
    evidence = {"endpoint": endpoint, "arm": arm, "counters": counters,
                "power_w": power, "total_pj": power["total"] * annotation["duration_ps"],
                "annotation": annotation, "pin_coverage": annotated / (annotated + unannotated),
                "sha256": {str(p.relative_to(ROOT)): sha(p) for p in
                           (*physical, tcl,
                            HERE / "gate_engine.hpp", fixture, sim_log, log, saif)}}
    print(arm, counters["cycles"], evidence["total_pj"], evidence["pin_coverage"], flush=True)
    return evidence


def main():
    global LOCAL
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interval", nargs="+", type=int, choices=(1, 2, 4, 8, 16), default=(4,))
    parser.add_argument("--reuse-circuit", action="store_true")
    parser.add_argument("--physical-tag", default="pair")
    parser.add_argument("--cycle-source", default="packed_sweep")
    parser.add_argument("--batch", type=int, choices=(1, 2, 4), default=1)
    parser.add_argument("--stage", choices=("extracted-rc", "placement-rc"), default="extracted-rc")
    parser.add_argument("--minimal", action="store_true", help="Replay Posit16, FP16 and FP32 only")
    args = parser.parse_args()
    assert all(re.fullmatch(r"[A-Za-z0-9_-]+", name) for name in (args.physical_tag, args.cycle_source))
    tag_suffix = "" if args.stage == "extracted-rc" else "-" + args.stage
    out = (HERE if args.physical_tag == "pair" and not tag_suffix else
           HERE / "followup" / f"power-{args.physical_tag}{tag_suffix}")
    if out != HERE:
        LOCAL = LOCAL / (args.physical_tag + tag_suffix)
        out.mkdir(parents=True, exist_ok=True)
    LOCAL.mkdir(parents=True, exist_ok=True)
    source = (HERE / "drive.cpp").read_text().replace('#include "Vcompare_top.h"', '#include "gate_engine.hpp"')
    (LOCAL / "driver.cpp").write_text(source)
    original = (PRIOR / "simulate.cpp").read_text()
    (LOCAL / "liberty_simulator.inc").write_text(original.replace("half_period_ps = 22500;", "half_period_ps = 10000;"))
    subprocess.run(["c++", "-std=c++17", "-O3", f"-DPACKED_BATCH={args.batch}", f"-I{HERE}",
                    f"-I{LOCAL}", str(LOCAL / "driver.cpp"),
                    "-o", str(LOCAL / "simulate")], check=True, timeout=90)
    variants = ("posit", "ieee")
    with ThreadPoolExecutor(max_workers=2) as pool:
        records = pool.map(lambda e: prepare(e, args.reuse_circuit, args.physical_tag, out, args.stage), variants)
        netlist = dict(zip(variants, records, strict=True))
    cases = {"p16": "posit", "p16-expanded": "posit", "fp16": "ieee", "bf16": "ieee", "fp32": "ieee"}
    if args.minimal:
        del cases["bf16"]
        del cases["p16-expanded"]
    if args.batch == 1:
        data = [r for r in cohort(HERE / args.cycle_source) if r["label"] == LABEL]
    else:
        cases.pop("p16-expanded", None)
        data = [r for r in json.loads((out.parent / "batch-sweep.json").read_text())
                if r["k"] == 256 and r["batch"] == args.batch]
    for interval in args.interval:
        with ThreadPoolExecutor(max_workers=3) as pool:
            rows = list(pool.map(lambda arm: measure(
                arm, cases[arm], netlist[cases[arm]], pick(data, arm, interval), interval, out,
                args.batch, args.stage), cases))
        p16, fp32 = rows[0], rows[-1]
        threshold = ((p16["total_pj"] - fp32["total_pj"]) /
                     (fp32["counters"]["weight_reads"] - p16["counters"]["weight_reads"]))
        payload = {"clock_ns": 20, "max_k": 256, "batch": args.batch, "fixture": LABEL,
                   "periodic_interval": interval, "parasitics": args.stage,
                   "return_latency": 12, "arms": rows, "p16_fp32_break_even_read_pj": threshold}
        name = "engine-power-k256" if interval == 4 else f"engine-power-k256-interval{interval}"
        (out / f"{name}.json").write_text(json.dumps(payload, indent=2) + "\n")


if __name__ == "__main__":
    main()
