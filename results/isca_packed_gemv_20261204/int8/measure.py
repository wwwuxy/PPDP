#!/usr/bin/env python3
"""Verify INT8 GEMV with ordered FP32 reference and actual beat counts."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import ctypes
import json
import struct
import subprocess

import numpy as np

from build_hw import HERE, ROOT, sha
from fixtures import ORACLE, columns, error, read_trace
from quantize import quantize

MODELS = ("qwen3-0.6b", "gpt2", "gemma3-1b")
LOCAL = HERE / "local"


def tile(values):
    m, k = values.shape
    return np.ascontiguousarray(values.reshape(m // 8, 8, k // 4, 4).transpose(0, 2, 1, 3))


def pack(codes, scales):
    metadata = np.zeros((codes.shape[0] // 8, 16), dtype=np.uint8)
    metadata[:, :8] = scales.view(np.uint8).reshape(-1, 8)
    return np.concatenate([metadata, tile(codes).view(np.uint8).reshape(metadata.shape[0], -1)], axis=1)


def fixture(label, model, weights, vector, library, sources, full_projection, boundary=False):
    rows, depth = weights.shape
    assert rows % 8 == 0 and depth % 4 == 0 and 0 < depth <= 8192
    vector = np.ascontiguousarray(vector, dtype="<f4")
    if boundary:
        codes = np.array([[127, 0, 1, -2], [-127, 1, 0, 2]] * 8, dtype=np.int8)
        scales = np.array([-128, -128, -127, -127, -126, -126, -8, -8, -4, -4, 0, 0, 12, 12, 90, 90],
                          dtype=np.int8)
        rounded = np.ldexp(codes.astype(np.float64), scales.astype(np.int16)[:, None]).astype("<f4")
        weights = rounded
    else:
        codes, scales, rounded = quantize(weights)
    expected = columns(library, vector, rounded, False)
    assert np.isfinite(expected).all()
    exact = weights.astype(np.float64) @ vector.astype(np.float64)
    fp32 = columns(library, vector, np.ascontiguousarray(weights, dtype="<f4"), False)
    folder = LOCAL / "fixtures" / label
    folder.mkdir(parents=True, exist_ok=True)
    recorded = []
    for arm, fmt, data in (("int8-pow2", 3, pack(codes, scales)),
                           ("int8-pow2-expanded", 0, tile(rounded))):
        path = folder / f"{arm}.bin"
        with path.open("wb") as f:
            f.write(struct.pack("<5I", 0x384d4550, rows, depth, fmt, 0))
            for payload in (data, vector, expected):
                f.write(payload.tobytes())
        recorded.append({"arm": arm, "format": fmt, "file": str(path.relative_to(HERE)),
                         "sha256": sha(path), "weight_bytes": data.nbytes,
                         "scale_bytes": rows * 2 if fmt == 3 else 0,
                         "activation_bytes": vector.nbytes, "output_bytes": expected.nbytes})
    record = {"label": label, "model": model, "m": rows, "k": depth, "full_projection": full_projection,
              "projection": "mlp.down_proj" if not boundary else None, "token": 32 if not boundary else None,
              "scale_exponent_range": [int(scales.min()), int(scales.max())],
              "weight_nrmse": error(weights, rounded), "nrmse": error(exact, expected),
              "nrmse_vs_ordered_ieee": error(fp32, expected), "arms": recorded,
              "inputs": {str(path.relative_to(ROOT)): sha(path) for path in [ORACLE, *sources]}}
    (HERE / f"{label}.json").write_text(json.dumps(record, indent=2) + "\n")
    return record


def measure(job):
    record, arm, interval, latency, streaming, binary = job
    source = HERE / arm["file"]
    assert arm["sha256"] == sha(source)
    suffix = "" if latency == 1 else f"-latency{latency}"
    log = HERE / "logs" / f"{record['label']}-{arm['arm']}-{interval}-{streaming}{suffix}.log"
    cmd = [binary, source, str(interval), str(latency), str(streaming)]
    run = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True, timeout=360)
    log.write_text(run.stdout + run.stderr)
    if run.returncode:
        raise RuntimeError(f"{log.name}: {run.stderr.strip()}")
    output = json.loads(run.stdout)
    assert (output["interval"], output["memory_latency"], output["streaming"]) == (interval, latency, streaming)
    assert output["mismatches"] == output["exchange_groups"] == 0
    assert output["mac_groups"] * 4 == record["m"] * record["k"]
    assert output["vector_reads"] * 16 == arm["activation_bytes"]
    assert output["weight_reads"] * 16 == arm["weight_bytes"]
    assert output["scale_reads"] * 16 == arm["scale_bytes"]
    assert output["writes"] * 16 == arm["output_bytes"]
    assert output["cycles"] == sum(output[f"{phase}_cycles"] for phase in ("vector", "weight", "write"))
    if not streaming:
        assert output["overlap_cycles"] == 0
    fields = ("label", "model", "m", "k", "full_projection", "weight_nrmse", "nrmse", "nrmse_vs_ordered_ieee")
    return {**{key: record[key] for key in fields}, "arm": arm["arm"], "weight_bytes": arm["weight_bytes"],
            "scale_bytes": arm["scale_bytes"], **output, "fixture_sha256": arm["sha256"],
            "log": str(log.relative_to(HERE)), "log_sha256": sha(log)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", nargs="+", choices=MODELS, default=MODELS)
    parser.add_argument("--rows", type=int, default=32, help="0 selects full projection width")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--mode", nargs="+", type=int, choices=(0, 1), default=(1, 0))
    parser.add_argument("--latency", nargs="+", type=int, choices=(1, 12), default=(1,))
    parser.add_argument("--tag", default="tiles")
    args = parser.parse_args()
    if not args.tag.isalnum():
        parser.error("tag must be alphanumeric")
    library = ctypes.CDLL(str(ORACLE))
    binary = LOCAL / "obj/Vcompare_top"
    assert sha(binary) == json.loads((HERE / "build.json").read_text())["binary_sha256"]
    (HERE / "logs").mkdir(exist_ok=True)
    cohorts = []
    for model in args.models:
        weights, vectors, sources = read_trace(model, "mlp.down_proj")
        rows = args.rows or weights.shape[0]
        if rows > weights.shape[0]:
            raise ValueError(f"Too many rows requested for {model}")
        label = f"{model}-mlp-down_proj-{rows}x{weights.shape[1]}-t32"
        cohorts.append(fixture(label, model, weights[:rows], vectors[32], library, sources,
                               rows == weights.shape[0]))
    if args.rows:
        cohorts.append(fixture("boundary-16x4", "boundary", np.zeros((16, 4), "<f4"),
                               np.array([1, -1, 1, 1], "<f4"), library, [], False, boundary=True))
    jobs = [(record, arm, interval, latency, streaming, binary) for record in cohorts for arm in record["arms"]
            for interval in (1, 4) for latency in args.latency for streaming in args.mode]
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        outputs = list(pool.map(measure, jobs))
    with (HERE / f"{args.tag}.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(outputs[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(outputs)
    print(f"{len(outputs)} bit-exact INT8 or expanded cases", flush=True)


if __name__ == "__main__":
    main()
