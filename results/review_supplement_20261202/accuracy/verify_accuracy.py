#!/usr/bin/env python3
"""Independent audit of committed numerical outputs and ignored raw operands."""
from __future__ import annotations

import csv
import decimal
import hashlib
import json
import math
import random
import struct
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def posit_integer(raw, width=32):
    """Independent integer decoding in units 2^-149 (also virtual 33-bit)."""
    if raw == 0: return 0
    sign = raw >> (width-1)
    magnitude = ((1 << width)-raw) if sign else raw
    text = f"{magnitude:0{width}b}"[1:]
    run = len(text)-len(text.lstrip(text[0]))
    regime = run-1 if text[0] == "1" else -run
    rest = text[run+1:]
    exponent = int((rest[:2]+"00")[:2], 2)
    fraction = rest[2:]
    mantissa = (1 << len(fraction)) + (int(fraction, 2) if fraction else 0)
    value = mantissa << (149 + 4*regime + exponent-len(fraction))
    return -value if sign else value


def independent_encode(raw):
    f = struct.unpack("<f", struct.pack("<I", raw))[0]
    if not math.isfinite(f): return 0x80000000
    if f == 0: return 0
    num, den = abs(f).as_integer_ratio()
    exact = (num << 149)//den
    if exact <= posit_integer(1): rounded = 1
    elif exact >= posit_integer(0x7fffffff): rounded = 0x7fffffff
    else:
        lo, hi = 1, 0x7fffffff
        while hi-lo > 1:
            mid = (lo+hi)//2
            if posit_integer(mid) <= exact: lo = mid
            else: hi = mid
        threshold = posit_integer(lo*2+1, 33)
        rounded = lo if exact < threshold or (exact == threshold and lo%2 == 0) else hi
    return ((1 << 32)-rounded) if f < 0 else rounded


def close(a, b):
    return math.isclose(float(a), float(b), rel_tol=3e-14, abs_tol=1e-30)


def main():
    import run_accuracy
    kernel = run_accuracy.Kernel()
    rng = np.random.default_rng(0xD07F32)
    raw = rng.integers(0, 1 << 32, 20000, dtype=np.uint32)
    special = np.array([0, 0x80000000, 1, 0x80000001, 0x7f800000,
                        0x7fc00000, 0x7f7fffff, 0xff7fffff], np.uint32)
    raw = np.concatenate([raw, special])
    encoded = kernel.encode(raw)
    assert all(int(y) == independent_encode(int(x)) for x, y in zip(raw, encoded))

    manifest = json.loads((HERE / "input-manifest.json").read_text())
    builds = json.loads((HERE / "build-manifest.json").read_text())
    checked_files = 0
    for filename, expected in builds["sha256"].items():
        assert digest(ROOT / filename) == expected, filename
        checked_files += 1
    samples = {}
    golden_f64 = {}
    decimal_checked = 0
    fsum_checked = 0
    with decimal.localcontext() as context:
        context.prec = 500
        D = decimal.Decimal
        unit = D(2) ** -298
        for profile, info in manifest.items():
            tracedir = ROOT / info["trace_root"]
            for filename, expected in info["sha256"].items():
                assert digest(tracedir / filename) == expected, filename
                checked_files += 1
            for mod in info["calibration"]:
                filename = ROOT / mod["sample_file"]
                assert digest(filename) == mod["sample_sha256"], filename
                checked_files += 1
                data = np.load(filename)
                a = data["input_bits"].view(np.float32)
                b = data["weight_bits"].view(np.float32)
                coords = data["coordinates"]
                key = (profile, mod["module"])
                assert np.all((coords[:, 0] >= 32) & (coords[:, 0] < 128))
                assert len(set(map(tuple, coords.tolist()))) == len(coords)
                # math.fsum: each binary32 product is exact in binary64 (48 bits).
                refs = [math.fsum(float(x)*float(y) for x,y in zip(ar, br)) for ar,br in zip(a,b)]
                golden_f64[key] = refs
                fsum_checked += len(refs)
                # Separate Decimal implementation gives an exact (not f64) check.
                decimals = {}
                for i in (0, len(a)//2, len(a)-1):
                    exact = sum((D.from_float(float(x))*D.from_float(float(y))
                                 for x,y in zip(a[i], b[i])), D(0))
                    integer = exact/unit
                    assert integer == integer.to_integral_exact()
                    decimals[i] = int(integer)
                    decimal_checked += 1
                samples[key] = (a,b,coords,mod,decimals)

    rawrows = list(csv.DictReader((HERE / "dot-results.csv").open()))
    groups = defaultdict(list)
    seen = set()
    for row in rawrows:
        key = (row["profile"], row["module"])
        i, fmt = int(row["sample"]), row["format"]
        assert (*key,i,fmt) not in seen
        seen.add((*key,i,fmt))
        a,b,coords,mod,decimals = samples[key]
        assert (int(row["token"]),int(row["channel"])) == tuple(coords[i])
        assert int(row["k"]) == a.shape[1]
        ref = int(row["reference_integer_units_2^-298"])
        assert math.ldexp(float(ref),-298) == golden_f64[key][i]
        assert float(row["reference"]) == math.ldexp(float(ref),-298)
        if i in decimals: assert ref == decimals[i]
        bits = int(row["output_bits_hex"],16)
        out = (math.ldexp(float(posit_integer(bits)),-149) if fmt == "p32_es2_fma"
               else struct.unpack("<f",struct.pack("<I",bits))[0])
        assert out == float(row["output"])
        num,den = out.as_integer_ratio()
        diff = ((num << 298)//den)-ref
        assert math.ldexp(float(diff),-298) == float(row["error"])
        if fmt == "int8_int32":
            sx,sw = float(row["activation_scale"]),float(row["weight_scale"])
            assert sx == mod["activation_scale"]
            assert sw == mod["weight_scales"][int(row["channel"])]
            qa = np.clip(np.rint(a[i].astype(np.float64)/sx),-127,127).astype(np.int32)
            qb = np.clip(np.rint(b[i].astype(np.float64)/sw),-127,127).astype(np.int32)
            exact_acc = sum(int(x)*int(y) for x,y in zip(qa,qb))
            assert exact_acc == int(row["int8_accumulator"])
            assert a.shape[1]*127**2 <= 2**31-1
            assert np.float32((float(exact_acc)*sx)*sw) == out
        groups[(*key,fmt)].append(row)
    assert len(rawrows) == len(samples)*256*6
    projection = json.loads((HERE / "per-projection.json").read_text())
    for row in projection:
        rs = groups[(row["profile"],row["module"],row["format"])]
        assert len(rs) == row["n"] == 256
        sse = math.fsum(float(r["error"])**2 for r in rs)
        rsq = math.fsum(float(r["reference"])**2 for r in rs)
        assert close(sse,row["sse"]) and close(rsq,row["reference_sumsq"])
        assert close(math.sqrt(sse/rsq),row["nrmse"])
        assert close(max(abs(float(r["error"])) for r in rs),row["max_abs_error"])
        assert row["nonfinite_output_n"] == row["operand_nonfinite"] == row["input_overflow_n"] == row["int32_overflow_n"] == 0
    pooled = json.loads((HERE / "pooled.json").read_text())
    for row in pooled:
        selected = [p for p in projection if p["format"] == row["format"] and
                    (row["profile"] == "ALL" or p["profile"] == row["profile"])]
        assert sum(p["n"] for p in selected) == row["n"]
        assert close(math.sqrt(math.fsum(p["sse"] for p in selected)/
                               math.fsum(p["reference_sumsq"] for p in selected)),row["nrmse"])
    result = {"status":"PASS", "raw_result_rows":len(rawrows), "projections":len(samples),
              "schemes":6, "independent_posit_input_cases":len(raw),
              "exact_decimal_dot_checks":decimal_checked,
              "independent_fsum_dot_checks":fsum_checked,
              "raw_errors_and_encodings_checked":len(rawrows),
              "hashes_checked":checked_files, "int8_accumulators_checked":len(rawrows)//6,
              "per_projection_aggregates_checked":len(projection), "pooled_aggregates_checked":len(pooled),
              "verify_script_sha256":digest(Path(__file__)),
              "limitations":"Conversion/output overflow counters verified; intermediate overflow/saturation is not instrumented."}
    (HERE / "verification.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result,indent=2))


if __name__ == "__main__":
    main()
