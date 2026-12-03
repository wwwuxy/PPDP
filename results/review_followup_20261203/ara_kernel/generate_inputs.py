#!/usr/bin/env python3
"""Generate exact signed dyadic FP32 and signed INT32 fixtures and reference bits."""

import hashlib
import json
import struct
from pathlib import Path


ROWS = 128
REDUCTION = 256


def fp32_bits(numerator, shift):
    if not numerator:
        return 0
    magnitude = abs(numerator)
    highest_bit = magnitude.bit_length() - 1
    assert 0 <= highest_bit <= 23
    exponent = highest_bit - shift + 127
    assert 1 <= exponent <= 254
    return ((numerator < 0) << 31) | (exponent << 23) | ((magnitude << (23 - highest_bit)) & 0x7fffff)


def pack_words(words):
    return b"".join(struct.pack("<I", word) for word in words)


def checksum(words):
    value = 2166136261
    for word in words:
        value = ((value ^ word) * 16777619) & 0xffffffff
    return value


def generate(directory):
    state = 0x4D415476

    def draw_numerators(count):
        nonlocal state
        output = []
        for _ in range(count):
            state = (1664525 * state + 1013904223) & 0xffffffff
            output.append((state >> 16) % 61 - 30)
        return output

    matrix = draw_numerators(ROWS * REDUCTION)
    vector = draw_numerators(REDUCTION)
    sums = [sum(matrix[row * REDUCTION + k] * vector[k] for k in range(REDUCTION))
            for row in range(ROWS)]
    assert max(abs(value) for value in matrix) * max(abs(value) for value in vector) * REDUCTION < 2**24

    data = {}
    for dtype in ("fp32", "int32"):
        arrays = {"matrix": matrix, "vector": vector, "expected": sums}
        checks = {}
        for name, values in arrays.items():
            shift = {"matrix": 4, "vector": 3, "expected": 7}[name]
            words = [fp32_bits(value, shift) if dtype == "fp32" else value & 0xffffffff
                     for value in values]
            filename = directory / f"{dtype}-{name}.bin"
            raw = pack_words(words)
            filename.write_bytes(raw)
            checks[name] = {"bytes": len(raw), "min_numerator": min(values), "max_numerator": max(values),
                            "distinct": len(set(values)), "sha256": hashlib.sha256(raw).hexdigest()}
            if name == "expected":
                checks["expected_checksum"] = checksum(words)
        data[dtype] = checks
        asm = directory / f"{dtype}-data.S"
        lines = ['.section .data', '.balign 128']
        for name in arrays:
            lines += [f'.globl {name}', f'{name}:',
                      f'.incbin "{directory / f"{dtype}-{name}.bin"}"',
                      '.zero 4', '.balign 128']
        asm.write_text("\n".join(lines) + "\n")
    return data


if __name__ == "__main__":
    experiment = Path(__file__).resolve().parent
    directory = experiment / "local"
    directory.mkdir(exist_ok=True)
    (experiment / "inputs.json").write_text(json.dumps(generate(directory), indent=2) + "\n")
