"""Integer/rational references; no host float constructs encodings or goldens."""
from fractions import Fraction
from functools import lru_cache


@lru_cache(maxsize=262144)
def positive_value(raw, width=32):
    if raw == 0:
        return Fraction(0)
    bit, run = width - 2, 0
    regime_bit = (raw >> bit) & 1
    while bit >= 0 and ((raw >> bit) & 1) == regime_bit:
        bit -= 1
        run += 1
    regime = run - 1 if regime_bit else -run
    bit -= 1
    exponent = 0
    for _ in range(2):
        exponent = 2 * exponent + (((raw >> bit) & 1) if bit >= 0 else 0)
        bit -= 1
    fraction_bits = max(0, bit + 1)
    coefficient = (1 << fraction_bits) | (raw & ((1 << fraction_bits) - 1))
    power = regime * 4 + exponent - fraction_bits
    return Fraction(coefficient << max(power, 0), 1 << max(-power, 0))


def p32_value(bits):
    if bits == 0x80000000:
        raise ValueError('NaR has no real value')
    negative = bool(bits >> 31)
    magnitude = (-bits) & 0xffffffff if negative else bits
    value = positive_value(magnitude)
    return -value if negative else value


@lru_cache(maxsize=262144)
def p32_round(value):
    if value == 0:
        return 0
    negative, value = value < 0, abs(value)
    if value <= positive_value(1):
        magnitude = 1
    elif value >= positive_value(0x7fffffff):
        magnitude = 0x7fffffff
    else:
        low, high = 1, 0x7fffffff
        while high - low > 1:
            midpoint = (low + high) // 2
            if positive_value(midpoint) <= value:
                low = midpoint
            else:
                high = midpoint
        threshold = positive_value((low << 1) | 1, 33)
        magnitude = low if value < threshold or (value == threshold and low % 2 == 0) else high
    return (-magnitude) & 0xffffffff if negative else magnitude


def p32_op(op, a, b):
    if 0x80000000 in (a, b):
        return 0x80000000
    a, b = p32_value(a), p32_value(b)
    return p32_round(a + b if op == 1 else a * b)


def f32_value(bits):
    exponent, fraction = (bits >> 23) & 255, bits & 0x7fffff
    if exponent == 255:
        raise ValueError('nonfinite FP32 is outside trace scope')
    coefficient = fraction if exponent == 0 else fraction | 0x800000
    power = -149 if exponent == 0 else exponent - 150
    value = Fraction(coefficient << max(power, 0), 1 << max(-power, 0))
    return -value if bits >> 31 else value


def even_shift(integer, shift):
    if shift <= 0:
        return integer << -shift
    q, r = divmod(integer, 1 << shift)
    return q + (r > (1 << (shift - 1)) or (r == (1 << (shift - 1)) and q & 1))


def f32_pack(integer, scale, zero_sign=0):
    if integer == 0:
        return zero_sign << 31
    sign, magnitude = (integer < 0) << 31, abs(integer)
    exponent = magnitude.bit_length() - 1 + scale
    if exponent < -126:
        return sign | even_shift(magnitude, -149 - scale)
    significand = even_shift(magnitude, magnitude.bit_length() - 24)
    if significand == 1 << 24:
        significand >>= 1
        exponent += 1
    if exponent > 127:
        return sign | 0x7f800000
    return sign | ((exponent + 127) << 23) | (significand & 0x7fffff)


def f32_round(value):
    assert value.denominator & (value.denominator - 1) == 0
    return f32_pack(value.numerator, -(value.denominator.bit_length() - 1))


def f32_op(op, a, b):
    av, bv = f32_value(a), f32_value(b)
    exact = av + bv if op == 1 else av * bv
    bits = f32_round(exact)
    if exact == 0:
        bits = ((a & b) & 0x80000000) if op == 1 else ((a ^ b) & 0x80000000)
    return bits


def f32_bisect(exact):
    if exact == 0:
        return 0
    sign, target = (0x80000000 if exact < 0 else 0), abs(exact)
    low, high = 0, 0x7f7ffffe
    while low < high:
        middle = (low + high + 1) // 2
        if f32_value(middle) <= target:
            low = middle
        else:
            high = middle - 1
    lower, upper = f32_value(low), f32_value(low + 1)
    down, up = target - lower, upper - target
    selected = low if down < up or (down == up and low % 2 == 0) else low + 1
    return sign | selected
