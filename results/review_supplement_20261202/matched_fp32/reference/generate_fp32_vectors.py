"""Exact raw-bit FP32 oracle and reproducible G0 vector generation.

Each binary record is 16 little-endian uint32 words (64 bytes):
row_id, opcode, seed, active_prefix, a[0:4], b[0:4], golden[0:4].
The only filter is the independent input/output numeric domain, before RTL runs.
"""
import argparse
import csv
import json
import random
import struct
from pathlib import Path

SEEDS = (0x46503332, 0x524E4530, 0x54414945)


def decode(bits):
    exponent, fraction = (bits >> 23) & 255, bits & 0x7FFFFF
    if exponent == 255:
        raise ValueError('special input is outside the finite reference domain')
    significand = fraction if exponent == 0 else 0x800000 | fraction
    return (-significand if bits >> 31 else significand,
            -149 if exponent == 0 else exponent - 150)


def round_even(integer, shift):
    if shift <= 0:
        return integer << -shift
    quotient, remainder = divmod(integer, 1 << shift)
    half = 1 << (shift - 1)
    return quotient + (remainder > half or (remainder == half and quotient & 1))


def pack(integer, scale, zero_sign=0):
    if integer == 0:
        return zero_sign << 31
    sign, magnitude = (integer < 0) << 31, abs(integer)
    exponent = magnitude.bit_length() - 1 + scale
    if exponent < -126:
        return sign | round_even(magnitude, -149 - scale)
    significand = round_even(magnitude, magnitude.bit_length() - 24)
    if significand == 1 << 24:
        significand >>= 1
        exponent += 1
    if exponent > 127:
        return sign | 0x7F800000
    return sign | ((exponent + 127) << 23) | (significand & 0x7FFFFF)


def fp32(op, a, b):
    a_integer, a_scale = decode(a)
    b_integer, b_scale = decode(b)
    if op == 1:
        scale = min(a_scale, b_scale)
        exact = (a_integer << (a_scale - scale)) + (b_integer << (b_scale - scale))
        return pack(exact, scale, (a >> 31) & (b >> 31))
    if op == 3:
        return pack(a_integer * b_integer, a_scale + b_scale, (a ^ b) >> 31)
    raise ValueError(f'unsupported opcode {op}')


def classification(bits):
    exponent, fraction = (bits >> 23) & 255, bits & 0x7FFFFF
    if exponent == 0:
        return 'zero' if fraction == 0 else 'subnormal'
    if exponent == 255:
        return 'infinity' if fraction == 0 else 'nan'
    return 'finite_normal'


DIRECTED = {
    1: [
        (0x3FC00000, 0x3FA00000, 'nonzero_tail'),
        (0x3F800000, 0x33800000, 'tie_even_down'),
        (0x3F800001, 0x33800000, 'tie_odd_up'),
        (0x3FFFFFFF, 0x33800000, 'tie_round_carry'),
        (0x3F800001, 0xBF800000, 'strong_cancellation'),
        (0xBF800001, 0x3F800000, 'negative_cancellation'),
        (0x3F800000, 0x33800001, 'above_half_ulp'),
        (0xBF800001, 0xB3800000, 'negative_tie_odd'),
    ],
    3: [
        (0x3FC00000, 0x3FC00000, 'nontrivial_product'),
        (0x3F800003, 0x3FC00000, 'tie_even_down'),
        (0x3F800001, 0x3FC00000, 'tie_odd_up'),
        (0x3FFFFFFF, 0x3F800001, 'round_carry'),
        (0xBF800001, 0x3FC00000, 'negative_tie_odd'),
        (0x3F800001, 0x3F800001, 'nonzero_product_tail'),
        (0x3FFFFFFF, 0x3FFFFFFF, 'large_significands'),
        (0x3F000001, 0x40000001, 'mixed_exponents'),
    ],
}


def generate(output, requests):
    output.mkdir(parents=True, exist_ok=True)
    rows, excluded, metadata = [], [], []

    def add_row(op, seed, values):
        row_id = len(rows) + 1
        rows.append(struct.pack('<16I', row_id, op, seed, len(values),
                                *(v[0] for v in values), *(v[1] for v in values),
                                *(fp32(op, v[0], v[1]) for v in values)))
        for lane, (a, b, label) in enumerate(values):
            metadata.append((row_id, op, f'0x{seed:08x}', lane, label,
                             'finite_normal_inputs_and_output',
                             f'{a:08x}', f'{b:08x}', f'{fp32(op, a, b):08x}'))

    for op, cases in DIRECTED.items():
        for start in range(0, len(cases), 4):
            add_row(op, 0, cases[start:start + 4])
    smoke_rows = len(rows)
    for seed in SEEDS:
        for op in (1, 3):
            rng, accepted, candidate = random.Random(seed ^ op), [], 0
            while len(accepted) < requests * 4:
                exponent_a, exponent_b = rng.randrange(95, 160), rng.randrange(95, 160)
                a = (rng.getrandbits(1) << 31) | (exponent_a << 23) | rng.getrandbits(23)
                b = (rng.getrandbits(1) << 31) | (exponent_b << 23) | rng.getrandbits(23)
                label = 'uniform_raw_mantissa_exponent_-32_to_32'
                if op == 1 and candidate % 4 == 0:
                    b = (a ^ 0x80000000) + rng.choice((-3, -2, -1, 0, 1, 2, 3))
                    label = 'near_cancellation'
                golden = fp32(op, a, b)
                if all(classification(x) == 'finite_normal' for x in (a, b, golden)):
                    accepted.append((a, b, label))
                else:
                    excluded.append({'op': op, 'seed': f'0x{seed:08x}',
                                     'candidate': candidate, 'a': f'{a:08x}',
                                     'b': f'{b:08x}', 'golden': f'{golden:08x}',
                                     'reason': 'outside_predeclared_normal_main_domain'})
                candidate += 1
            for start in range(0, len(accepted), 4):
                add_row(op, seed, accepted[start:start + 4])
    (output / 'g0.bin').write_bytes(b''.join(rows))
    (output / 'smoke.bin').write_bytes(b''.join(rows[:smoke_rows]))
    # Independent literal routing controls and single-tuple failure reproducers.
    controls = [
        (1, (0x3F800000, 0x40000000, 0xBF800000, 0xC0000000),
         (0x3F800000, 0x3F800000, 0xBF800000, 0xBF800000),
         (0x40000000, 0x40400000, 0xC0000000, 0xC0400000)),
        (3, (0x3F800000, 0x3F800000, 0x40000000, 0xBF800000),
         (0x3F800000, 0x40000000, 0x40000000, 0x3F800000),
         (0x3F800000, 0x40000000, 0x40800000, 0xBF800000)),
    ]
    (output / 'routing.bin').write_bytes(b''.join(
        struct.pack('<16I', i + 1, op, 0, 4, *a, *b, *golden)
        for i, (op, a, b, golden) in enumerate(controls)))
    for op, name, b, golden in ((1, 'first-add', 0x3FA00000, 0x40300000),
                                (3, 'first-mul', 0x3FC00000, 0x40100000)):
        (output / f'{name}.bin').write_bytes(struct.pack('<16I', 1, op, 0, 4,
                                                        *([0x3FC00000] * 4),
                                                        *([b] * 4), *([golden] * 4)))
    with (output / 'cases.tsv').open('w') as stream:
        writer = csv.writer(stream, delimiter='\t', lineterminator='\n')
        writer.writerow(('row_id', 'opcode', 'seed', 'lane', 'category', 'domain', 'a', 'b', 'golden'))
        writer.writerows(metadata)
    # Explicitly keep boundaries outside the initial G0 DUT run; no IEEE claim follows.
    for bits in (0, 0x80000000, 1, 0x007FFFFF, 0x00800000, 0x7F7FFFFF,
                 0x7F800000, 0xFF800000, 0x7FC00000, 0x7F800001):
        excluded.append({'a': f'{bits:08x}', 'class': classification(bits),
                         'reason': 'boundary_stratum_not_executed_in_initial_G0'})
    with (output / 'excluded.jsonl').open('w') as stream:
        for row in excluded:
            stream.write(json.dumps(row, sort_keys=True) + '\n')
    summary = {'requests': len(rows), 'scalar_results': len(metadata),
               'random_requests_per_seed_per_op': requests, 'smoke_requests': smoke_rows,
               'seeds': [f'0x{x:08x}' for x in SEEDS], 'excluded_entries': len(excluded),
               'domain': 'finite_normal_inputs_and_finite_normal_nonzero_output',
               'rounding': 'RNE', 'encoding': '<16I, 64 bytes, lane 0 first'}
    (output / 'generation.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, sort_keys=True))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--requests-per-seed', type=int, default=1000)
    args = parser.parse_args()
    generate(args.output, args.requests_per_seed)
