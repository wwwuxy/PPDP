#!/usr/bin/env python3
"""Replay one shared weight payload with 1, 2 or 4 genuine activation vectors."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import ctypes
import json
from pathlib import Path
import struct
import subprocess
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from build import sha  # noqa: E402
from fixtures import ORACLE, columns, error, posit16, read_trace  # noqa: E402

FORMATS = {"p16": 1, "fp16": 2, "bf16": 3, "fp32": 0}


def encode(w, arm):
    if arm == "p16":
        raw, _ = posit16(w)
        return raw, raw.astype("<u4") << 16
    if arm == "fp16":
        raw = w.astype("<f2")
        return raw, raw.astype("<f4")
    if arm == "bf16":
        words = w.view("<u4")
        raw = ((words + 0x7fff + ((words >> 16) & 1)) >> 16).astype("<u2")
        return raw, (raw.astype("<u4") << 16).view("<f4")
    return w, w


def fixture(w, vectors, arm, path):
    m, k = w.shape
    b = len(vectors)
    assert m % 8 == k % 4 == 0 and vectors.shape == (b, k)
    posit = arm == "p16"
    raw, encoded = encode(w, arm)
    oracle = ctypes.CDLL(str(ORACLE))
    reference = np.stack([columns(oracle, vector, encoded, posit) for vector in vectors])
    weight_bytes = m * k * raw.itemsize
    weights = raw.reshape(m//8, 8, k//4, 4).transpose(0, 2, 1, 3)
    activation = vectors.reshape(b, k//4, 4).transpose(1, 0, 2)
    outputs = reference.reshape(b, m//8, 8).transpose(1, 0, 2)
    with path.open("wb") as stream:
        stream.write(struct.pack("<5I", 0x564d4550, m, k, FORMATS[arm], posit))
        for data in weights, activation, outputs:
            stream.write(data.tobytes())
    return reference, weight_bytes


def run_rtl(path, batch, interval, latency, log, simulator_suffix=""):
    tag = f"batch{batch}{simulator_suffix}"
    simulator = HERE.parent / f"local/{tag}/Vcompare_top"
    record = json.loads((HERE.parent / f"build-{tag}.json").read_text())
    assert sha(simulator) == record["binary_sha256"]
    result = subprocess.run([simulator, path, str(interval), str(latency), "1"],
                            capture_output=True, text=True, timeout=300)
    log.write_text(result.stdout + result.stderr)
    result.check_returncode()
    values = json.loads(result.stdout)
    assert values["mismatches"] == 0
    return dict(values, log=str(log.relative_to(HERE)), log_sha256=sha(log),
                simulator_tag=tag, simulator_sha256=record["binary_sha256"])


def measure(path, rows, k, batch, arm, weight_bytes, interval, latency, log, simulator_suffix=""):
    counters = run_rtl(path, batch, interval, latency, log, simulator_suffix)
    assert counters["weight_reads"] * 16 == weight_bytes
    assert counters["vector_reads"] * 16 == 4 * k * batch
    assert counters["writes"] * 16 == 4 * rows * batch
    assert counters["mac_groups"] * 4 == rows * k * batch
    return dict(batch=batch, m=rows, k=k, arm=arm, fixture_sha256=sha(path),
                weight_bytes=weight_bytes, **counters)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interval", type=int, nargs="+", default=(1, 2, 4, 8))
    parser.add_argument("--latency", type=int, default=12)
    parser.add_argument("--jobs", type=int, default=5)
    args = parser.parse_args()
    local = HERE / "local/batch-fixtures"
    log_dir = HERE / "batch-logs"
    local.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(exist_ok=True)
    jobs = []
    for model, k in (("qwen3-0.6b", 12), ("qwen3-0.6b", 256),
                     ("qwen3-0.6b", 3072), ("gemma3-1b", 6912)):
        weights, activations, source = read_trace(model, "mlp.down_proj")
        w = np.ascontiguousarray(weights[:32, :k])
        for batch in (1, 2, 4):
            vectors = np.ascontiguousarray(activations[32:32+batch, :k])
            assert len(np.unique(vectors, axis=0)) == batch
            exact = vectors.astype(np.float64) @ w.astype(np.float64).T
            for arm in FORMATS:
                name = f"{model}-k{k}-b{batch}-{arm}"
                path = local / f"{name}.bin"
                expected, weight_bytes = fixture(w, vectors, arm, path)
                jobs.extend((model, error(exact, expected), path, *w.shape, batch, arm, weight_bytes,
                             interval, args.latency, log_dir / f"{name}-i{interval}.log")
                            for interval in args.interval)

    def run(job):
        model, nrmse, *inputs = job
        return dict(model=model, nrmse=nrmse, **measure(*inputs))

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        rows = list(pool.map(run, jobs))
    (HERE / "batch-sweep.json").write_text(json.dumps(rows, indent=2) + "\n")
    print(f"{len(rows)} bit-exact workloads")


if __name__ == "__main__":
    main()
