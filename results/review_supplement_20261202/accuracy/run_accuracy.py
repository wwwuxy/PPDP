#!/usr/bin/env python3
"""Offline, isolated sampled linear-dot numerical comparison; see protocol.md."""
from __future__ import annotations

import argparse
import csv
import ctypes as ct
import hashlib
import json
import math
import os
import platform
import random
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SUPPLEMENT = HERE.parent
REFERENCE = SUPPLEMENT / "local/SoftPosit-rne-corrected"
PROFILES = ("qwen3-0.6b", "gemma3-1b", "phi4-mini")
FORMATS = ("p32_es2_fma", "fp32_fma", "bf16_fp32_fma", "fp16_fp32_fma",
           "e5m2_fp32_fma", "int8_int32")
SEED = 0x20261202


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def save_json(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n")


def run(command, handle):
    print("$ " + " ".join(map(str, command)), file=handle, flush=True)
    subprocess.run(list(map(str, command)), check=True, stdout=handle, stderr=subprocess.STDOUT)


def build():
    builddir = HERE / "local/build"
    builddir.mkdir(parents=True, exist_ok=True)
    source = REFERENCE / "source"
    includes = ["-I" + str(source / "include"),
                "-I" + str(REFERENCE / "build/Linux-x86_64-GCC"),
                "-I" + str(source / "8086-SSE")]
    units = ("p32_mulAdd", "s_mulAddP32", "s_addMagsP32", "s_subMagsP32")
    with (HERE / "logs/build.log").open("w") as log:
        objects = []
        for name in units:
            obj = builddir / (name + ".o")
            # This upstream snapshot has C++ field initializers in its headers.
            run(["g++", "-x", "c++", "-std=c++17", "-O2", "-fPIC", "-DSOFTPOSIT_FAST_INT64", "-DINLINE_LEVEL=5",
                 *includes, "-c", source / (name + ".c"), "-o", obj], log)
            objects.append(obj)
        run(["ar", "rcs", builddir / "libsoftposit-accuracy.a", *objects], log)
        run(["g++", "-std=c++17", "-O2", "-fPIC", "-shared", "-ffp-contract=off",
             "-frounding-math", "-fno-fast-math", *includes, HERE / "accuracy_kernel.cpp",
             builddir / "libsoftposit-accuracy.a", "-lm", "-o", builddir / "libaccuracy.so"], log)
    files = [source / (name + ".c") for name in units]
    files += sorted((source / "include").glob("*.h"))
    files += [REFERENCE / "build/Linux-x86_64-GCC/platform.h",
              REFERENCE / "dfpvu-reference.json", HERE / "accuracy_kernel.cpp",
              HERE / "run_accuracy.py", builddir / "libsoftposit-accuracy.a",
              builddir / "libaccuracy.so", ROOT / "tools/export_llm_p32_trace.py"]
    save_json(HERE / "build-manifest.json", {
        "reference": json.loads((REFERENCE / "dfpvu-reference.json").read_text()),
        "source_validation": json.loads((SUPPLEMENT / "reference/reference-validation.json").read_text()),
        "sha256": {str(p.relative_to(ROOT)): sha256(p) for p in files},
        "compiler": subprocess.check_output(["g++", "--version"], text=True).splitlines()[0],
    })


class Kernel:
    def __init__(self):
        self.lib = ct.CDLL(str(HERE / "local/build/libaccuracy.so"))
        self.lib.accuracy_init.restype = ct.c_uint
        self.fp_control = self.lib.accuracy_init()
        self.control_name = "fpcr" if platform.machine() == "aarch64" else "mxcsr"
        disabled = ((1 << 24) | (1 << 19)) if self.control_name == "fpcr" else ((1 << 15) | (1 << 6))
        assert self.fp_control & disabled == 0
        self.lib.encode_p32.argtypes = [ct.c_void_p, ct.c_void_p, ct.c_size_t]
        self.lib.dot_f32.argtypes = [ct.c_void_p, ct.c_void_p, ct.c_void_p,
                                     ct.c_size_t, ct.c_size_t]
        self.lib.dot_p32.argtypes = [ct.c_void_p] * 4 + [ct.c_size_t, ct.c_size_t]

    def encode(self, bits):
        bits = np.ascontiguousarray(bits, dtype=np.uint32)
        unique, inverse = np.unique(bits, return_inverse=True)
        encoded = np.empty_like(unique)
        self.lib.encode_p32(unique.ctypes.data, encoded.ctypes.data, unique.size)
        return np.ascontiguousarray(encoded[inverse].reshape(bits.shape))

    def fma(self, a, b):
        a, b = (np.ascontiguousarray(t, dtype=np.float32) for t in (a, b))
        out = np.empty(a.shape[0], dtype=np.float32)
        self.lib.dot_f32(a.ctypes.data, b.ctypes.data, out.ctypes.data, *a.shape)
        return out

    def p32(self, a, b):
        a, b = self.encode(a.view(np.uint32)), self.encode(b.view(np.uint32))
        raw = np.empty(a.shape[0], dtype=np.uint32)
        out = np.empty(a.shape[0], dtype=np.float64)
        self.lib.dot_p32(a.ctypes.data, b.ctypes.data, raw.ctypes.data,
                         out.ctypes.data, *a.shape)
        return out, raw, a, b


def f32_units(bits):
    """Signed exact integer units of 2^-149, from a raw IEEE binary32 word."""
    bits = int(bits)
    exponent, fraction = (bits >> 23) & 255, bits & 0x7fffff
    if exponent == 255:
        raise ValueError("nonfinite captured operand")
    sig = (fraction | 0x800000) if exponent else fraction
    value = sig << (exponent - 1 if exponent else 0)
    return -value if bits >> 31 else value


def exact_dots(a, b):
    ab, bb = a.view(np.uint32), b.view(np.uint32)
    unique = np.unique(np.concatenate([ab.ravel(), bb.ravel()]))
    units = {int(bits): f32_units(bits) for bits in unique}
    # Python integer products and sums: no rounding, no BLAS reference.
    return [sum(units[x] * units[y] for x, y in zip(ar.tolist(), br.tolist()))
            for ar, br in zip(ab, bb)]


def binary_round(a, expbits, fracbits):
    """Bit based RNE to an IEEE-like finite/subnormal format, then exact f32 decode.

    All operands here are finite binary32. Overflow returns signed infinity;
    subnormal values are preserved (no FTZ). No intermediate FP16 conversion.
    """
    bits = np.asarray(a, dtype=np.float32).view(np.uint32)
    sign = bits & np.uint32(0x80000000)
    mag = bits & np.uint32(0x7fffffff)
    exponent = (mag >> 23).astype(np.int32) - 127
    bias = (1 << (expbits - 1)) - 1
    emin, emax = 1 - bias, bias
    normal = exponent >= emin
    shift = 23 - fracbits
    # Normal inputs: adding lower-half minus one + retained LSB implements RNE.
    rounded = ((mag.astype(np.uint64) + (1 << (shift - 1)) - 1 +
                ((mag >> shift) & 1)) >> shift) << shift
    result = rounded.astype(np.uint32)
    over = rounded >= np.uint64((emax + 128) << 23)
    result[over] = np.uint32(0x7f800000)
    # Subnormals: unit = 2^(emin-fracbits). Binary64 represents input and
    # power-of-two scaling exactly, including binary32 subnormals; rint is RNE.
    sub = ~normal
    if np.any(sub):
        value = np.ldexp(a.astype(np.float64)[sub], fracbits - emin)
        decoded = np.ldexp(np.rint(value), emin - fracbits).astype(np.float32)
        result[sub] = decoded.view(np.uint32) & np.uint32(0x7fffffff)
    return np.ascontiguousarray((result | sign).view(np.float32))


def self_check(kernel):
    import torch
    torch.set_num_threads(8)
    rng = np.random.default_rng(SEED)
    raw = rng.integers(0, 1 << 32, size=200000, dtype=np.uint32)
    raw = raw[(raw & 0x7f800000) != 0x7f800000]
    # Exhaustive target encodings and all adjacent finite-target midpoints,
    # together with binary32 nextafter neighbors, cover ties and subnormals.
    check_counts = {}
    for name, eb, fb, dtype in (("bf16", 8, 7, torch.bfloat16),
                                ("fp16", 5, 10, torch.float16),
                                ("e5m2", 5, 2, torch.float8_e5m2)):
        values = torch.arange(1 << (eb + fb + 1), dtype=torch.int32)
        narrow = values.to(torch.uint16 if eb + fb + 1 == 16 else torch.uint8)
        targets = narrow.view(dtype).to(torch.float32).numpy()
        positive = np.sort(targets[np.isfinite(targets) & (targets >= 0)])
        mid = ((positive[:-1].astype(np.float64) + positive[1:]) * 0.5).astype(np.float32)
        mid = np.concatenate([mid, -mid])
        corpus = np.concatenate([raw.view(np.float32), targets[np.isfinite(targets)], mid,
                                 np.nextafter(mid, np.float32(-np.inf)),
                                 np.nextafter(mid, np.float32(np.inf)),
                                 np.array([61439., 61440., 65504., 65520., -65520.], np.float32)])
        actual = binary_round(corpus, eb, fb)
        expected = torch.from_numpy(corpus.copy()).to(dtype).to(torch.float32).numpy()
        mismatch = actual.view(np.uint32) != expected.view(np.uint32)
        if np.any(mismatch):
            raise AssertionError(f"{name} conversion mismatches: {int(mismatch.sum())}")
        check_counts[name] = {"cases": int(corpus.size), "torch_mismatches": 0}
    # A fused operation anchor distinguishes one-rounding FMA from mul then add.
    a = np.array([[np.float32(1 + 2**-23), -1]], dtype=np.float32)
    b = np.array([[np.float32(1 - 2**-23), 1]], dtype=np.float32)
    fused = kernel.fma(a[:, ::-1].copy(), b[:, ::-1].copy())[0]
    assert fused == -2.0**-46, fused
    assert exact_dots(a, b)[0] == -(1 << (298 - 46))
    sub_a = np.array([[1], [0x80000001], [0x00800000]], np.uint32).view(np.float32)
    sub_b = np.array([[0x3f800000], [0x3f800000], [0x3f000000]], np.uint32).view(np.float32)
    assert np.array_equal(kernel.fma(sub_a, sub_b).view(np.uint32),
                          np.array([1, 0x80000001, 0x00400000], np.uint32))
    # Raw Posit anchors: zero, +/-1, minpos clamp, finite overflow clamp.
    anchors = np.array([0, 0x80000000, 0x3f800000, 0xbf800000, 1,
                        0x80000001, 0x7f7fffff, 0xff7fffff], dtype=np.uint32)
    expected = np.array([0, 0, 0x40000000, 0xc0000000, 1,
                         0xffffffff, 0x7fffffff, 0x80000001], dtype=np.uint32)
    assert np.array_equal(kernel.encode(anchors), expected)
    save_json(HERE / "numeric-self-check.json", {
        "torch": torch.__version__, "conversion": check_counts,
        "fp32_fma_anchor": float(fused), "fma_anchor_pass": True,
        "exact_integer_dot_anchor_pass": True, "fp32_subnormal_anchors": 3,
        "p32_input_anchors": len(anchors),
        kernel.control_name: kernel.fp_control, "gradual_underflow": True,
    })
    print("Numeric self-check:", check_counts, flush=True)


def sample_seed(profile, name):
    return SEED ^ int.from_bytes(hashlib.sha256((profile + ":" + name).encode()).digest()[:8], "little")


def quant_stats(source, quantized):
    return {"operand_occurrences": int(source.size),
            "source_zero": int(np.count_nonzero(source == 0)),
            "quantized_zero": int(np.count_nonzero(quantized == 0)),
            "nonzero_to_zero": int(np.count_nonzero((source != 0) & (quantized == 0))),
            "operand_nonfinite": int(np.count_nonzero(~np.isfinite(quantized))),
            "input_overflow_n": int(np.count_nonzero(np.isinf(quantized))),
            "input_saturation_n": 0, "p32_minpos_clamp_n": 0,
            "int32_overflow_n": 0}


def metrics(profile, module, fmt, reference, prediction, k, stats):
    errors, refs = [], []
    nonfinite = 0
    for exact, output in zip(reference, prediction):
        refs.append(math.ldexp(float(exact), -298))
        if not math.isfinite(output):
            nonfinite += 1
            continue
        numerator, denominator = float(output).as_integer_ratio()
        # All evaluated outputs are binary32/Posit32 and lie on the 2^-298 grid.
        diff = ((numerator << 298) // denominator) - exact
        errors.append(math.ldexp(float(diff), -298))
    sumsq_ref = math.fsum(x*x for x in refs)
    sse = math.fsum(e*e for e in errors)
    return {"profile": profile, "module": module, "format": fmt, "n": len(reference),
            "k": int(k), "finite_output_n": len(errors), "nonfinite_output_n": nonfinite,
            "reference_zero_n": sum(x == 0 for x in reference),
            "output_zero_n": int(np.count_nonzero(prediction == 0)),
            "sse": sse, "reference_sumsq": sumsq_ref,
            "nrmse": math.sqrt(sse/sumsq_ref) if sumsq_ref and not nonfinite else None,
            "max_abs_error": max(map(abs, errors)) if not nonfinite else None,
            "mean_abs_error": math.fsum(map(abs, errors))/len(errors) if errors else None,
            **stats}, errors


def evaluate(kernel, profiles, samples):
    summary, manifest, coordinates = [], {}, []
    rawpath = HERE / "dot-results.csv"
    with rawpath.open("w", newline="") as rawhandle:
        fieldnames = ["profile", "module", "sample", "token", "channel", "k", "format",
                      "output", "output_bits_hex", "reference_integer_units_2^-298",
                      "reference", "error", "int8_accumulator", "activation_scale", "weight_scale"]
        writer = csv.DictWriter(rawhandle, fieldnames=fieldnames)
        writer.writeheader()
        for profile in profiles:
            tracedir = HERE / "local/trace-float32" / profile
            metadata = json.loads((tracedir / "metadata.json").read_text())
            provenance = json.loads((tracedir / "reference-provenance.json").read_text())
            actual = {m["name"]: m["compute_dtypes"] for m in provenance["modules"]}
            assert all(all(dtype == "torch.float32" for dtype in d.values()) for d in actual.values())
            identity = {"trace_root": str(tracedir.relative_to(ROOT)), "metadata": metadata,
                        "actual_dtypes": actual, "sha256": {}, "calibration": []}
            for filename in ("metadata.json", "reference-provenance.json"):
                identity["sha256"][filename] = sha256(tracedir / filename)
            manifest[profile] = identity
            for module in metadata["modules"]:
                name, prefix = module["name"], module["artifact_prefix"]
                x = np.memmap(tracedir / (prefix + ".input.f32"), mode="r", dtype="<f4",
                              shape=tuple(module["input_shape"]))
                w = np.memmap(tracedir / (prefix + ".weight.f32"), mode="r", dtype="<f4",
                              shape=tuple(module["weight_shape"]))
                assert x.shape[0] == 128 and x.shape[1] == w.shape[1]
                assert np.isfinite(x).all() and np.isfinite(w).all()
                for tensor in ("input", "weight", "output"):
                    filename = prefix + "." + tensor + ".f32"
                    identity["sha256"][filename] = sha256(tracedir / filename)
                rng = random.Random(sample_seed(profile, name))
                flat = rng.sample(range(96*w.shape[0]), samples)
                tc = np.array([(32 + i//w.shape[0], i % w.shape[0]) for i in flat])
                a = np.ascontiguousarray(x[tc[:, 0]])
                b = np.ascontiguousarray(w[tc[:, 1]])
                references = exact_dots(a, b)
                savedir = HERE / "local/samples" / profile
                savedir.mkdir(parents=True, exist_ok=True)
                samplefile = savedir / (prefix + ".npz")
                np.savez_compressed(samplefile, input_bits=a.view(np.uint32),
                                    weight_bits=b.view(np.uint32), coordinates=tc)
                coordinates.extend({"profile": profile, "module": name, "sample": i,
                                    "token": int(t), "channel": int(c), "k": x.shape[1],
                                    "seed": sample_seed(profile, name)}
                                   for i, (t, c) in enumerate(tc))
                sx = float(np.max(np.abs(x[:32]))) / 127.0
                if not sx: sx = 1.0
                # Weight calibration is per output channel from immutable weights.
                sw_all = np.max(np.abs(w), axis=1).astype(np.float64) / 127.0
                sw_all[sw_all == 0] = 1.0
                sw = sw_all[tc[:, 1]]
                identity["calibration"].append({"module": name, "activation_scale": sx,
                    "activation_scale_hex": sx.hex(), "weight_scale_min": float(sw_all.min()),
                    "weight_scale_max": float(sw_all.max()),
                    "weight_scales": sw_all.tolist(),
                    "sample_file": str(samplefile.relative_to(ROOT)),
                    "sample_sha256": sha256(samplefile)})
                for fmt in FORMATS:
                    intacc = None
                    if fmt == "p32_es2_fma":
                        pred, raw, qa, qb = kernel.p32(a, b)
                        stats = {"operand_occurrences": int(a.size + b.size),
                                 "source_zero": int(np.count_nonzero(a == 0) + np.count_nonzero(b == 0)),
                                 "quantized_zero": int(np.count_nonzero(qa == 0) + np.count_nonzero(qb == 0)),
                                 "nonzero_to_zero": 0, "operand_nonfinite": 0,
                                 "input_overflow_n": int(np.count_nonzero(np.abs(a.astype(np.float64)) > 2.0**120) +
                                                         np.count_nonzero(np.abs(b.astype(np.float64)) > 2.0**120)),
                                 "p32_minpos_clamp_n": int(np.count_nonzero((a != 0) & (np.abs(a.astype(np.float64)) < 2.0**-120)) +
                                                          np.count_nonzero((b != 0) & (np.abs(b.astype(np.float64)) < 2.0**-120))),
                                 "int32_overflow_n": 0}
                        stats["input_saturation_n"] = stats["input_overflow_n"]
                    elif fmt == "int8_int32":
                        ua, ub = np.rint(a.astype(np.float64)/sx), np.rint(b.astype(np.float64)/sw[:, None])
                        qa, qb = np.clip(ua, -127, 127).astype(np.int32), np.clip(ub, -127, 127).astype(np.int32)
                        assert a.shape[1] * 127**2 <= np.iinfo(np.int32).max
                        intacc = np.sum(qa.astype(np.int64)*qb, axis=1, dtype=np.int64)
                        assert np.all(np.abs(intacc) <= np.iinfo(np.int32).max)
                        pred = ((intacc.astype(np.float64)*sx)*sw).astype(np.float32)
                        raw = pred.view(np.uint32)
                        stats = quant_stats(np.concatenate([a, b]), np.concatenate([qa, qb]))
                        stats["clipped_operand_n"] = int(np.count_nonzero(np.abs(ua) > 127) + np.count_nonzero(np.abs(ub) > 127))
                        stats["input_saturation_n"] = stats["clipped_operand_n"]
                    else:
                        spec = {"bf16_fp32_fma": (8, 7), "fp16_fp32_fma": (5, 10),
                                "e5m2_fp32_fma": (5, 2)}.get(fmt)
                        qa, qb = (binary_round(t, *spec) for t in (a, b)) if spec else (a, b)
                        pred = kernel.fma(qa, qb)
                        raw = pred.view(np.uint32)
                        stats = quant_stats(np.concatenate([a, b]), np.concatenate([qa, qb]))
                    stats.setdefault("clipped_operand_n", 0)
                    row, errors = metrics(profile, name, fmt, references, pred, x.shape[1], stats)
                    summary.append(row)
                    assert row["nonfinite_output_n"] == 0, row
                    for i, ((t, c), ref, output, bits, error) in enumerate(zip(tc, references, pred, raw, errors)):
                        writer.writerow({"profile": profile, "module": name, "sample": i,
                            "token": int(t), "channel": int(c), "k": x.shape[1], "format": fmt,
                            "output": float(output), "output_bits_hex": f"{int(bits):08x}",
                            "reference_integer_units_2^-298": str(ref),
                            "reference": math.ldexp(float(ref), -298), "error": error,
                            "int8_accumulator": int(intacc[i]) if intacc is not None else "",
                            "activation_scale": sx if intacc is not None else "",
                            "weight_scale": float(sw[i]) if intacc is not None else ""})
                    rawhandle.flush()
                print(f"{profile} {name}: N={samples} K={x.shape[1]} complete", flush=True)
    with (HERE / "coordinates.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=coordinates[0].keys())
        writer.writeheader(); writer.writerows(coordinates)
    save_json(HERE / "input-manifest.json", manifest)
    save_json(HERE / "per-projection.json", summary)
    with (HERE / "per-projection.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=summary[0].keys())
        writer.writeheader(); writer.writerows(summary)
    pooled = []
    for profile in (*profiles, "ALL"):
        for fmt in FORMATS:
            selected = [r for r in summary if r["format"] == fmt and
                        (profile == "ALL" or r["profile"] == profile)]
            n = sum(r["n"] for r in selected)
            sse = math.fsum(r["sse"] for r in selected)
            rsq = math.fsum(r["reference_sumsq"] for r in selected)
            row = {"profile": profile, "format": fmt, "projection_n": len(selected), "n": n,
                   "nrmse": math.sqrt(sse/rsq),
                   "max_abs_error": max(r["max_abs_error"] for r in selected),
                   "mean_abs_error": math.fsum(r["mean_abs_error"]*r["n"] for r in selected)/n}
            for field in ("output_zero_n", "reference_zero_n", "nonfinite_output_n",
                          "operand_occurrences", "source_zero", "quantized_zero", "nonzero_to_zero",
                          "operand_nonfinite", "clipped_operand_n", "input_overflow_n",
                          "input_saturation_n", "p32_minpos_clamp_n", "int32_overflow_n"):
                row[field] = sum(r[field] for r in selected)
            pooled.append(row)
    save_json(HERE / "pooled.json", pooled)
    with (HERE / "pooled.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=pooled[0].keys())
        writer.writeheader(); writer.writerows(pooled)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profiles", nargs="+", choices=PROFILES, default=list(PROFILES))
    parser.add_argument("--samples", type=int, default=256)
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    started = time.time()
    (HERE / "logs").mkdir(exist_ok=True)
    build()
    kernel = Kernel()
    self_check(kernel)
    if not args.check_only:
        evaluate(kernel, args.profiles, args.samples)
    save_json(HERE / "run-provenance.json", {
        "argv": sys.argv, "seed": SEED, "samples_per_projection": args.samples,
        "python": sys.version, "numpy": np.__version__, "platform": platform.platform(),
        "calibration_tokens": list(range(32)), "test_tokens": list(range(32, 128)),
        "environment": {key: os.environ.get(key) for key in ("OMP_NUM_THREADS", "MKL_NUM_THREADS",
            "OPENBLAS_NUM_THREADS", "HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "PYTHONPATH")},
        "elapsed_seconds": time.time()-started, kernel.control_name: kernel.fp_control,
        "outputs_sha256": {name: sha256(HERE / name) for name in
                            ("coordinates.csv", "dot-results.csv", "per-projection.csv", "pooled.csv")
                            if (HERE / name).exists()}})
    print("Finished in", time.time()-started, "seconds", flush=True)


if __name__ == "__main__":
    main()
