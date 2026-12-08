#!/usr/bin/env python3
"""Replay real 32x256 Qwen3 and GPT-2 projections on the placed GEMV engines."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import ctypes
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys

import numpy as np

OUT = Path(__file__).resolve().parent
EXPERIMENT = OUT.parents[2]
sys.path[:0] = [str(EXPERIMENT), str(EXPERIMENT / "int8")]

from build import HERE, ROOT, sha
from build_hw import driver, scheduler
from fixtures import ORACLE, columns, read_trace
from followup.bench_batch import fixture
from map_engine import LIBERTY, OPENROAD, PLATFORM, YOSYS, run
from measure import pack
from power_engine import PRIOR, activity
from quantize import quantize

ROWS, K, TOKEN = 32, 256, 32
BATCH, INTERVAL, LATENCY, CLOCK_NS = 1, 4, 12, 20
STANDARD = {"p16": "posit", "fp16": "ieee", "bf16": "ieee", "fp32": "ieee"}
MODELS = {"qwen3": "qwen3-0.6b", "gpt2": "gpt2"}
LOCAL = OUT / "local"
PLACEMENT = HERE / "followup/power_placement.tcl"


def digests(files):
    return {str(path.relative_to(ROOT)): sha(path) for path in files}


def int8_fixture(matrix, vector, path):
    # Keep the full-row scale used by the full-layer measurements when slicing K.
    codes, scales, decoded = quantize(matrix[:ROWS])
    weights = pack(codes[:, :K], scales)
    oracle = ctypes.CDLL(str(ORACLE))
    expected = columns(oracle, vector, decoded[:, :K], False)
    assert weights.nbytes == ROWS * K + ROWS // 8 * 16
    assert np.isfinite(expected).all()
    with path.open("xb") as stream:
        stream.write(struct.pack("<5I", 0x384d4550, ROWS, K, 3, 0))
        for payload in (weights, vector, expected):
            stream.write(payload.tobytes())
    return weights.nbytes, [int(scales.min()), int(scales.max())]


def prepare_fixture(model, arm, path):
    weights, activations, trace = read_trace(MODELS[model], "mlp.down_proj")
    vector = np.ascontiguousarray(activations[TOKEN, :K])
    if arm == "int8":
        nbytes, scale_range = int8_fixture(weights, vector, path)
    else:
        assert not path.exists()
        block = np.ascontiguousarray(weights[:ROWS, :K])
        _, nbytes = fixture(block, vector[None], arm, path)
        scale_range = None
    return nbytes, scale_range, digests([ORACLE, *trace])


def standard_circuit(endpoint):
    physical = HERE / f"local/engine-map/{endpoint}-k256-cross-tile"
    gate = HERE / "local/engine-power/cross-tile-placement-rc"
    return physical, gate / f"{endpoint}.circuit", gate / "simulate"


def int8_circuit():
    physical = LOCAL / "int8"
    source = physical / "packed_gemv.sv"
    assert source.read_text() == scheduler((HERE / "packed_gemv.sv").read_text())
    script = (f"read_liberty -lib {LIBERTY}; read_verilog grt.v; "
              "hierarchy -check -top packed_gemv; write_json grt.json")
    run([YOSYS, "-Q", "-T", "-p", script], physical, OUT / "engine-int8-link.log", 120)
    module = load_module(physical)
    ports = {}
    for name, port in module["ports"].items():
        bits = port["bits"]
        if len(bits) == 128:
            for index in range(4):
                ports[name + str(index)] = dict(port, bits=bits[32 * index:32 * (index + 1)])
        else:
            assert len(bits) <= 32
            ports[name] = port
    circuit = physical / "int8.circuit"
    activity.circuit_description(dict(module, ports=ports), circuit)
    source = driver((HERE / "drive.cpp").read_text())
    assert source == (HERE / "int8/local/followup-source/drive.cpp").read_text()
    harness = physical / "driver.cpp"
    harness.write_text(source.replace('#include "Vcompare_top.h"', '#include "gate_engine.hpp"'))
    simulator = (PRIOR / "simulate.cpp").read_text()
    (physical / "liberty_simulator.inc").write_text(
        simulator.replace("half_period_ps = 22500;", "half_period_ps = 10000;"))
    binary = physical / "simulate"
    run(["c++", "-std=c++17", "-O3", f"-I{HERE}", f"-I{physical}", harness, "-o", binary],
        physical, OUT / "engine-int8-gate-build.log", 90)
    return physical, circuit, binary


def load_module(physical):
    return json.loads((physical / "grt.json").read_text())["modules"]["packed_gemv"]


def simulate(binary, fixture_path, log, env=None):
    result = subprocess.run([binary, fixture_path, str(INTERVAL), str(LATENCY), "1"],
                            cwd=HERE, env=env, text=True, capture_output=True, timeout=480)
    with log.open("x") as stream:
        stream.write(result.stdout + result.stderr)
    result.check_returncode()
    report = json.loads(result.stdout)
    assert report["mismatches"] == 0
    return report


def calibrate(model, arm, endpoint, circuit_files, module):
    physical, circuit, gate_sim = circuit_files
    label = f"{model}-{arm}"
    fixture_path = LOCAL / f"{label}.bin"
    nbytes, scale_range, inputs = prepare_fixture(model, arm, fixture_path)
    rtl_sim, manifest = ((HERE / "int8/local/followup/Vcompare_top", HERE / "int8/build-followup.json")
                         if arm == "int8" else
                         (HERE / "local/cross-tile/Vcompare_top", HERE / "build-cross-tile.json"))
    assert sha(rtl_sim) == json.loads(manifest.read_text())["binary_sha256"]
    rtl_log = OUT / f"engine-{label}-rtl.log"
    expected = simulate(rtl_sim, fixture_path, rtl_log)
    assert expected["weight_reads"] * 16 == nbytes
    assert expected["vector_reads"] * 16 == K * 4
    assert expected["writes"] * 16 == ROWS * 4
    assert expected["mac_groups"] * 4 == K * ROWS
    assert expected.get("scale_reads", 0) == (ROWS // 8 if arm == "int8" else 0)
    stats = LOCAL / f"{label}.activity"
    gate_log = OUT / f"engine-{label}-gate.log"
    gate_env = dict(os.environ, PACKED_GATE_CIRCUIT=str(circuit), PACKED_GATE_ACTIVITY=str(stats))
    counters = simulate(gate_sim, fixture_path, gate_log, gate_env)
    assert counters == expected, (counters, expected)
    saif = LOCAL / f"{label}.saif.gz"
    annotation = activity.saif(module, stats, saif)
    assert annotation["duration_ps"] == counters["cycles"] * CLOCK_NS * 1000
    power_log = OUT / f"engine-{label}-power.log"
    power_env = dict(os.environ, PPA_PLATFORM=str(PLATFORM), PPA_SAIF=str(saif))
    run([OPENROAD, "-no_init", "-no_splash", "-exit", PLACEMENT],
        physical, power_log, 150, power_env)
    report = power_log.read_text()
    power = json.loads(report[report.rindex("\n{"):])["Total"]
    annotated = int(re.search(r"^\s*saif\s+(\d+)\s*$", report, re.M)[1])
    unannotated = int(re.search(r"^\s*unannotated\s+(\d+)\s*$", report, re.M)[1])
    coverage = annotated / (annotated + unannotated)
    assert annotated == annotation["known_pins_emitted"] and coverage > 0.995
    energy = power["total"] * annotation["duration_ps"]
    hashes = digests([physical / "grt.odb", physical / "grt.v", physical / "grt.json",
                      gate_sim, rtl_sim, circuit, PLACEMENT, fixture_path,
                      manifest, rtl_log, gate_log, power_log, saif, LIBERTY,
                      HERE / "gate_engine.hpp", Path(__file__)])
    print(label, counters["cycles"], energy, coverage, flush=True)
    return {"model": MODELS[model], "arm": arm, "endpoint": endpoint,
            "rows": ROWS, "k": K, "token": TOKEN, "batch": BATCH,
            "weight_scale_exponent_range": scale_range, "counters": counters,
            "power_w": power, "total_pj": energy, "annotation": annotation,
            "pin_coverage": coverage, "sha256": inputs | hashes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=("gpt2-standard", "int8"))
    args = parser.parse_args()
    if args.group == "gpt2-standard":
        circuits = {endpoint: standard_circuit(endpoint) for endpoint in set(STANDARD.values())}
        cases = [("gpt2", arm, endpoint) for arm, endpoint in STANDARD.items()]
    else:
        circuits = {"int8": int8_circuit()}
        cases = [(name, "int8", "int8") for name in MODELS]
    modules = {endpoint: load_module(paths[0]) for endpoint, paths in circuits.items()}
    with ThreadPoolExecutor(max_workers=2) as workers:
        rows = list(workers.map(lambda case: calibrate(*case, circuits[case[2]], modules[case[2]]), cases))
    payload = {"clock_ns": CLOCK_NS, "periodic_interval": INTERVAL, "return_latency": LATENCY,
               "parasitics": "placement-rc", "arms": rows}
    with (OUT / f"{args.group}-calibration.json").open("x") as stream:
        json.dump(payload, stream, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
