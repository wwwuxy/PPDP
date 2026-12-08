#!/usr/bin/env python3
"""Independent references for matched gate simulation on synthetic and captured inputs."""
import ctypes
import ctypes.util
import random
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parent))
from fixtures import ORACLE, decode_positive


def float_bits(value):
    return struct.unpack('<I', struct.pack('<f', value))[0]


def as_float(bits):
    return struct.unpack('<f', struct.pack('<I', bits))[0]


class Reference:
    def __init__(self):
        self.lib = ctypes.CDLL(str(ORACLE))
        self.lib.p32_mulAdd.argtypes = [ctypes.c_uint32] * 3
        self.lib.p32_mulAdd.restype = ctypes.c_uint32
        self.lib.encode_p32.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
        self.lib.encode_p32.restype = None
        self.lib.accuracy_init()
        self.fma = ctypes.CDLL(ctypes.util.find_library('m')).fmaf
        self.fma.argtypes = [ctypes.c_float] * 3
        self.fma.restype = ctypes.c_float

    def encode(self, words):
        words = (ctypes.c_uint32 * len(words))(*words)
        output = (ctypes.c_uint32 * len(words))()
        self.lib.encode_p32(words, output, len(words))
        return list(output)

    @staticmethod
    def decode(words):
        def word_to_float(bits):
            if bits == 0x80000000:
                return 0x7fc00000
            magnitude = (-bits & 0xffffffff) if bits >> 31 else bits
            value = decode_positive(magnitude, 32)
            return float_bits(-value if bits >> 31 else value)
        return [word_to_float(bits) for bits in words]

    def accumulate(self, left, right, seed, posit):
        if posit:
            for x, y in zip(left, right, strict=True):
                seed = self.lib.p32_mulAdd(x, y, seed)
            return seed
        f = as_float(seed)
        for x, y in zip(left, right, strict=True):
            f = self.fma(as_float(x), as_float(y), f)
        return float_bits(f)

    def annotate(self, fields, variant):
        valid, tag = fields[:2]
        if variant == 'exchange':
            assert len(fields) == 6
            expected = (self.encode(fields[2:]) if tag else self.decode(fields[2:])) if valid else [0] * 4
            return [*fields, *expected]
        assert len(fields) == 11
        expected = self.accumulate(fields[2:6], fields[6:10], fields[10], variant == 'posit') if valid else 0
        return [*fields, expected]


def signed_probes(ref, variant):
    rng = random.Random(0x43525531)
    values = [0, -1, 1, 1.5, -1.25, 0.5, -0.5, 6, 0.125, -0.25, 0.75, -48, 19, 1.03125]
    extremes = [(2.0 ** -i) * s for i in (19, 30, 60, 100) for s in (-1, 1)]
    for index in range(528):
        if variant == 'exchange':
            direction = int(index < 264)
            if index % 264 >= 256:
                yield [0, direction, 0, 0, 0, 0]
                continue
            lhs = [float_bits(rng.choice(values + extremes)) for _ in range(4)]
            yield [1, direction, *(lhs if direction else ref.encode(lhs))]
            continue
        signed = [rng.choice(values) for _ in range(9)]
        if index >= 14:
            signed = [x + rng.randint(-999, 999) / 2048 for x in signed]
        if index == 0:
            signed = [-1.5, 2.0, -0.25, -7.0, 2.5, -0.5, -1.5, 0.25, 0.5]
        if index == 1:
            signed = [-1.0, 1.0, 1.0, 0.0, 1.0, 0.5, 0.25, 4.0, 0.25]
        words = [float_bits(x) for x in signed]
        yield [int(index % 9 != 7 and index < 520), index % 8, *(ref.encode(words) if variant == 'posit' else words)]


def workload(variant, name, source=None):
    reference = Reference()
    if source is not None:
        with source.open() as stream:
            for line in stream:
                if line.strip():
                    yield reference.annotate(list(map(lambda word: int(word, 16), line.split())), variant)
        return
    if name == 'idle':
        raw = ([0] * (6 if variant == 'exchange' else 11) for _ in range(256))
    elif name == 'signed':
        raw = signed_probes(reference, variant)
    else:
        raise ValueError(f'unknown built-in stimulus {name}')
    for fields in raw:
        yield reference.annotate(fields, variant)
