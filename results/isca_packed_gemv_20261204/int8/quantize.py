"""Symmetric INT8 weights with one signed power-of-two scale per output row."""
import numpy as np


def quantize(weights):
    """Return signed bytes, signed row exponents, and the exact binary32 decode."""
    if weights.ndim != 2 or not np.isfinite(weights).all():
        raise ValueError("Expected a finite matrix")
    rows = weights.astype(np.float64)
    peaks = np.max(np.abs(rows), axis=1)
    fractions, exponents = np.frexp(peaks / 127)
    # frexp represents exact powers of two with mantissa 0.5.
    exponents = np.where(peaks == 0, 0, exponents - (fractions == 0.5))
    exponents = exponents.clip(-128, 127).astype(np.int8)
    shifts = exponents.astype(np.int16)[:, None]
    codes = np.rint(np.ldexp(rows, -shifts)).clip(-127, 127).astype(np.int8)
    decoded = np.ldexp(codes.astype(np.float64), shifts).astype("<f4")
    if not np.isfinite(decoded).all():
        raise ValueError("The rounded weights overflow binary32")
    return codes, exponents, decoded
