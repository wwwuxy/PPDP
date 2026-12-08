#!/usr/bin/env python3
"""Include control, packing and local storage in matched engine mappings."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
import shlex
import subprocess

from build import BASE, CELLS, DEPENDENCIES, HERE, MODULES, ROOT, sha

PLATFORM = ROOT / "software/openroad_src/test/Nangate45"
LIBERTY = PLATFORM / "Nangate45_typ.lib"
YOSYS = BASE / "yosys-plugin-enabled/yosys"
PLUGIN = HERE.parent / "review_ara_ppa_20261204/area_power/local/slang-corrected/slang.so"
OPENROAD = ROOT / "software/bin/openroad"


def run(command, cwd, log, timeout, env=None):
    with log.open("x") as stream:
        print(shlex.join(map(str, command)), file=stream, flush=True)
        subprocess.run(command, cwd=cwd, stdout=stream, stderr=subprocess.STDOUT,
                       timeout=timeout, env=env, check=True)


def map_arm(name, max_k, attempt, configuration="base", batch=1):
    tag = f"{name}-k{max_k}-{attempt}"
    work = HERE / "local/engine-map" / tag
    work.mkdir(parents=True)
    top = "packed_gemv"
    if name == "posit":
        # The frozen DFPVU source bundles the math package used by its divider.
        inputs = [DEPENDENCIES[2], DEPENDENCIES[-1], *MODULES]
    else:
        inputs = [*DEPENDENCIES[:-1], MODULES[0], MODULES[2]]
    script = work / "map.ys"
    config = f"-G Posit={int(name == 'posit')} -G MaxK={max_k} -G FifoDepth=32"
    config += f" -G PrefetchTiles={int(configuration == 'prefetch')}"
    config += f" -G InterleaveChains={int(configuration != 'serial')}"
    config += f" -G Batch={batch}"
    config += f" -G ForceCanonical={int(configuration == 'expanded')}"
    script.write_text("\n".join([
        f"read_slang --ignore-assertions --top {top} {config} -I{CELLS}/include " +
        " ".join(map(str, inputs)),
        f"hierarchy -check -top {top}", f"synth -top {top} -flatten -noabc -noshare",
        f"dfflibmap -liberty {LIBERTY}", f"read_liberty -lib {LIBERTY}",
        f"abc -fast -liberty {LIBERTY} -D 20000", "clean", "check -mapped -assert",
        "hilomap -singleton -hicell LOGIC1_X1 Z -locell LOGIC0_X1 Z",
        f"tee -o stat.json stat -json -liberty {LIBERTY}",
        "write_verilog -noattr -noexpr netlist.v",
    ]) + "\n")
    map_log, sta_log = (HERE / f"engine-{tag}-{suffix}.log" for suffix in ("map", "sta"))
    run([YOSYS, "-Q", "-T", "-m", PLUGIN, "-s", script], work, map_log, 600)
    sta = HERE / "ppa/timing.tcl"
    env = dict(os.environ, PPA_PLATFORM=str(PLATFORM), PPA_PERIOD="20", PPA_TOP=top)
    run([OPENROAD, "-no_init", "-no_splash", "-exit", sta], work, sta_log, 150, env)
    stat = json.loads((work / "stat.json").read_text())["design"]
    timing = sta_log.read_text()
    evidence = {"variant": name, "configuration": configuration, "max_k": max_k, "fifo_depth": 32,
                "batch": batch, "activation_bits": max_k * batch * 32, "raw_fifo_bits": 32 * 128,
                "storage_implementation": "standard-cell flops; external memory excluded",
                "parasitics": "cell-only", "clock_period_ns": 20,
                "area_um2": stat["area"], "cells": stat["num_cells"],
                "setup_wns_ns": float(re.search(r"^worst slack max ([-\d.]+)", timing, re.M)[1]),
                "hold_wns_ns": float(re.search(r"^worst slack min ([-\d.]+)", timing, re.M)[1]),
                "sha256": {str(p.relative_to(ROOT)): sha(p) for p in
                           [*inputs, LIBERTY, PLUGIN, script, sta, work / "netlist.v", map_log, sta_log]}}
    print(tag, evidence["area_um2"], evidence["setup_wns_ns"], flush=True)
    return evidence


def place_arm(name, max_k, attempt, utilization=None):
    tag = f"{name}-k{max_k}-{attempt}"
    work = HERE / "local/engine-map" / tag
    script = HERE / "ppa/place.tcl"
    if utilization is not None:
        old = script.read_text()
        script = work / "place.tcl"
        script.write_text(old.replace("-utilization 40", f"-utilization {utilization}"))
    log = HERE / f"engine-{tag}-grt.log"
    env = dict(os.environ, PPA_PLATFORM=str(PLATFORM), PPA_PERIOD="20",
               PPA_TOP="packed_gemv", PPA_HOLD_REPAIR="1")
    run([OPENROAD, "-no_init", "-no_splash", "-exit", script], work, log, 720, env)
    trace = log.read_text()
    result = {"variant": name, "max_k": max_k, "fifo_depth": 32,
              "parasitics": "global route estimated", "clock_period_ns": 20,
              "area_um2": int(re.search(r"Design area (\d+) um\^2", trace)[1]),
              "setup_wns_ns": float(re.search(r"^worst slack max ([-\d.]+)", trace, re.M)[1]),
              "hold_wns_ns": float(re.search(r"^worst slack min ([-\d.]+)", trace, re.M)[1]),
              "electrical_violations": trace.count("(VIOLATED)"),
              "sha256": {str(p.relative_to(ROOT)): sha(p) for p in
                         [work / "netlist.v", work / "grt.v", work / "grt.odb", log, script]}}
    print(name, result["area_um2"], result["setup_wns_ns"], result["hold_wns_ns"], flush=True)
    return result


def route_arm(name, max_k, attempt):
    tag = f"{name}-k{max_k}-{attempt}"
    work = HERE / "local/engine-map" / tag
    script = HERE / "route_engine.tcl"
    log = HERE / f"engine-{tag}-route.log"
    env = dict(os.environ, PPA_PLATFORM=str(PLATFORM), PPA_PERIOD="20")
    run([OPENROAD, "-no_init", "-no_splash", "-exit", script], work, log, 650, env)
    trace = log.read_text()
    route = re.search(r"^PACKED_ENGINE_ROUTE drc=(\d+) connected=([01])", trace, re.M)
    result = {"variant": name, "max_k": max_k, "fifo_depth": 32,
              "drc": int(route[1]), "connected": route[2] == "1", "clock_period_ns": 20,
              "sha256": {str(p.relative_to(ROOT)): sha(p) for p in [script, log, work / "routed.odb"]}}
    if result["connected"]:
        result.update({"antenna": int(re.search(r"^PACKED_ENGINE_ANTENNA (\d+)", trace, re.M)[1]),
                       "setup_wns_ns": float(re.search(r"^worst slack max ([-\d.]+)", trace, re.M)[1]),
                       "hold_wns_ns": float(re.search(r"^worst slack min ([-\d.]+)", trace, re.M)[1]),
                       "electrical_violations": trace.count("(VIOLATED)"),
                       "area_um2": int(re.search(r"Design area (\d+) um\^2", trace)[1])})
    print(name, result, flush=True)
    return result


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-k", type=int, default=256)
    parser.add_argument("--tag", default="pair")
    parser.add_argument("--configuration", choices=("base", "prefetch", "serial", "expanded"), default="base")
    parser.add_argument("--batch", type=int, choices=(1, 2, 4), default=1)
    parser.add_argument("--utilization", type=int, choices=range(20, 56), metavar="20-55")
    stage_group = parser.add_mutually_exclusive_group()
    stage_group.add_argument("--place", action="store_true")
    stage_group.add_argument("--route", action="store_true")
    args = parser.parse_args()
    assert args.max_k >= 8 and (args.max_k & (args.max_k - 1)) == 0
    assert re.fullmatch(r"[a-zA-Z0-9_-]+", args.tag)
    stage = "routed" if args.route else "grt" if args.place else "map"
    if stage == "map":
        def measure(name, max_k, tag):
            return map_arm(name, max_k, tag, args.configuration, args.batch)
    elif stage == "grt":
        def measure(name, max_k, tag):
            return place_arm(name, max_k, tag, args.utilization)
    else:
        measure = route_arm
    with ThreadPoolExecutor(max_workers=2) as pool:
        result = list(pool.map(lambda name: measure(name, args.max_k, args.tag), ("posit", "ieee")))
    suffix = "" if args.tag == "pair" else "-" + args.tag
    (HERE / f"engine-{stage}-k{args.max_k}{suffix}.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
