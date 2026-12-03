"""Cross-check main-domain goldens by rational bisection over positive FP32 bits.

This intentionally does not import the direct integer packer. Its nearest-value
selection has no normalization, guard/round/sticky, or exponent-carry code.
"""
import argparse
import struct
from fractions import Fraction
from pathlib import Path


def value(bits):
    sign = -1 if bits & 0x80000000 else 1
    exponent, fraction = (bits >> 23) & 255, bits & 0x7FFFFF
    coefficient = fraction if exponent == 0 else fraction + 0x800000
    power = -149 if exponent == 0 else exponent - 150
    return sign * Fraction(coefficient << max(power, 0), 1 << max(-power, 0))


def nearest(exact):
    sign, target = (0x80000000 if exact < 0 else 0), abs(exact)
    low, high = 0, 0x7F7FFFFF
    while low < high:
        midpoint = (low + high + 1) // 2
        if value(midpoint) <= target:
            low = midpoint
        else:
            high = midpoint - 1
    lower, upper = value(low), value(low + 1)
    down, up = target - lower, upper - target
    selected = low if down < up or (down == up and low % 2 == 0) else low + 1
    return sign | selected


def check(path):
    data, checked = path.read_bytes(), 0
    if len(data) % 64:
        raise ValueError('partial record')
    for record in struct.iter_unpack('<16I', data):
        row_id, op, _, active = record[:4]
        for lane in range(active):
            a, b = value(record[4 + lane]), value(record[8 + lane])
            exact = a + b if op == 1 else a * b
            expected = nearest(exact)
            if expected != record[12 + lane]:
                raise AssertionError(f'row={row_id} lane={lane} bisection={expected:08x} file={record[12 + lane]:08x}')
            checked += 1
    print(f'Rational-bisection cross-check: {checked} exact raw-bit goldens, 0 disagreements')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('vectors', type=Path)
    check(parser.parse_args().vectors)
