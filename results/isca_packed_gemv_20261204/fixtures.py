#!/usr/bin/env python3
"""Prepare common real weights, packed controls, and independent ordered references."""
import argparse
import ctypes
import json
import math
import struct
from pathlib import Path

import numpy as np

from build import HERE, ROOT, sha

TRACE = HERE.parent / "review_supplement_20261202/accuracy/local/trace-float32"
ORACLE = HERE.parent / "review_followup_20261203/task_accuracy/local/libtask_accuracy.so"
ARMS = ("p16", "p16-expanded", "fp16", "fp16-expanded", "bf16", "bf16-expanded", "fp32")


def decode_positive(word, width):
    if not word:
        return 0.0
    index = width - 2
    polarity = (word >> index) & 1
    length = 0
    while index >= 0 and ((word >> index) & 1) == polarity:
        length += 1
        index -= 1
    regime = length - 1 if polarity else -length
    index -= 1
    exponent = 0
    for _ in range(2):
        exponent = exponent * 2 + ((word >> index) & 1 if index >= 0 else 0)
        index -= 1
    width_fraction = max(index + 1, 0)
    implicit = 1 << width_fraction
    return math.ldexp(1.0 + (word & (implicit - 1)) / implicit, 4 * regime + exponent)


def posit16(matrix):
    limit = 0x7fff
    thresholds = np.array([decode_positive(2 * i + 1, 17) for i in range(1, limit)], np.float64)
    decoded = np.array([decode_positive(i, 16) for i in range(limit + 1)], np.float32)
    assert decoded[0x4000] == 1.0 and decoded[1] == 2.0**-56
    mag = np.abs(matrix)
    slot = np.searchsorted(thresholds, mag, side="left") + 1
    round_up = (mag == thresholds[np.minimum(slot - 1, limit - 2)]) & ((slot & 1) != 0) & (slot < limit)
    positive = np.where(mag == 0, 0, slot + round_up).astype("<u2")
    codes = np.where(np.signbit(matrix), -positive, positive).astype("<u2")
    rounded = np.copysign(decoded[positive], matrix)
    return codes, rounded


def columns(library, vector, weights, posit):
    weights = np.ascontiguousarray(weights)
    result = np.empty(weights.shape[0], "<f4")
    run = library.project_p32 if posit else library.project_f32
    pointer = ctypes.c_void_p
    run.argtypes = [pointer, pointer, pointer, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
    run.restype = None
    if posit:
        encoded = np.empty_like(vector, dtype="<u4")
        library.encode_p32.argtypes = [pointer, pointer, ctypes.c_size_t]
        library.encode_p32.restype = None
        library.encode_p32(vector.ctypes.data, encoded.ctypes.data, vector.size)
        vector = encoded
    run(vector.ctypes.data, weights.ctypes.data, result.ctypes.data, 1,
        weights.shape[0], weights.shape[1], 6)
    return result


def error(reference, actual):
    a = actual.astype(np.float64)
    ref = reference.astype(np.float64)
    return float(np.linalg.norm(a - ref) / np.linalg.norm(ref))


def read_trace(model, projection):
    path = HERE / "local/trace/gpt2" if model == "gpt2" else TRACE / model
    metadata = path / "metadata.json"
    entry, = (row for row in json.loads(metadata.read_text())["modules"] if row["name"] == projection)
    prefix = entry.get("artifact_prefix", "006_mlp_down_proj")
    a, b = (path / f"{prefix}.{kind}.f32" for kind in ("input", "weight"))
    shape = entry.get("weight_shape")
    if shape is None:
        raise ValueError(f"Trace lacks a weight shape: {entry.keys()}")
    weights = np.fromfile(b, dtype="<f4").reshape(shape)
    vectors = np.fromfile(a, dtype="<f4").reshape(-1, shape[-1])
    return weights, vectors, [a, b, metadata]


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--model", choices=("qwen3-0.6b", "gemma3-1b", "phi4-mini", "gpt2"), required=True)
    args.add_argument("--projection", default="mlp.down_proj")
    args.add_argument("--rows", type=int, default=0, help="0 selects the full output width")
    args.add_argument("--depth", type=int, default=0, help="0 selects the full reduction")
    args.add_argument("--token", type=int, default=32)
    cli = args.parse_args()
    full_weights, vectors, source_paths = read_trace(cli.model, cli.projection)
    m, k = cli.rows or full_weights.shape[0], cli.depth or full_weights.shape[1]
    assert 0 < m <= full_weights.shape[0] and m % 8 == 0
    assert 0 < k <= full_weights.shape[1] and k % 4 == 0 and k <= 8192
    w = np.ascontiguousarray(full_weights[:m, :k])
    x = np.ascontiguousarray(vectors[cli.token, :k])
    assert np.isfinite(w).all() and np.isfinite(x).all()
    exact = w.astype(np.float64) @ x.astype(np.float64)
    bits, rounded_pos = posit16(w)
    half = w.astype("<f2")
    assert np.isfinite(half).all()
    words = w.view("<u4")
    bf_bits = ((words + 0x7fff + ((words >> 16) & 1)) >> 16).astype("<u2")
    rounded_half = half.astype("<f4")
    rounded_bf = (bf_bits.astype("<u4") << 16).view("<f4")
    posit32 = bits.astype("<u4") << 16
    library = ctypes.CDLL(str(ORACLE))
    references = {
        "p16": columns(library, x, posit32, True),
        "fp16": columns(library, x, rounded_half, False),
        "bf16": columns(library, x, rounded_bf, False),
        "fp32": columns(library, x, w, False),
    }
    inputs = {
        "p16": (1, True, bits, rounded_pos), "p16-expanded": (0, True, posit32, rounded_pos),
        "fp16": (2, False, half.view("<u2"), rounded_half),
        "fp16-expanded": (0, False, rounded_half, rounded_half),
        "bf16": (3, False, bf_bits, rounded_bf),
        "bf16-expanded": (0, False, rounded_bf, rounded_bf),
        "fp32": (0, False, w, w),
    }
    label = f"{cli.model}-{cli.projection.replace('.', '-')}-{m}x{k}-t{cli.token}"
    out = HERE / "local" / "fixtures" / label
    out.mkdir(parents=True, exist_ok=False)
    runs = []
    for arm in ARMS:
        fmt, posit, raw, numeric = inputs[arm]
        expected = references[arm.removesuffix("-expanded")]
        tiled = np.ascontiguousarray(raw.reshape(m // 8, 8, k // 4, 4).transpose(0, 2, 1, 3))
        fixture = out / f"{arm}.bin"
        with fixture.open("wb") as stream:
            stream.write(struct.pack("<5I", 0x564d4550, m, k, fmt, posit))
            for payload in tiled, x, expected:
                stream.write(payload.tobytes())
        runs.append({"arm": arm, "format": fmt, "posit": posit, "weight_bytes": tiled.nbytes,
                     "activation_bytes": x.nbytes, "output_bytes": expected.nbytes,
                     "weight_nrmse": error(w, numeric), "nrmse": error(exact, expected),
                     "nrmse_vs_ordered_ieee": error(references["fp32"], expected),
                     "sha256": sha(fixture), "path": str(fixture.relative_to(HERE))})
    controls = []
    for width in (8, 4):
        limit = 2**(width - 1) - 1
        per_row = np.max(np.abs(w), axis=1, keepdims=True).astype(np.float32) / limit
        per_row[per_row == 0] = 1.0
        dequant = (np.rint(w / per_row).clip(-limit, limit) * per_row).astype("<f4")
        predicted = columns(library, x, dequant, False)
        controls.append({"arm": f"int{width}-software", "weight_nrmse": error(w, dequant),
                        "nrmse": error(exact, predicted),
                        "weight_bytes_including_scales": m * k * width // 8 + m * 4})
    report = {"label": label, "model": cli.model, "projection": cli.projection, "token": cli.token,
              "m": m, "k": k, "full_projection": tuple(w.shape) == tuple(full_weights.shape),
              "sha256": {str(path.relative_to(ROOT)): sha(path) for path in [ORACLE, *source_paths]},
              "arms": runs, "low_bit_software_controls": controls}
    (out / "manifest.json").write_text(json.dumps(report, indent=2) + "\n")
    print(out / "manifest.json")


if __name__ == "__main__":
    main()
