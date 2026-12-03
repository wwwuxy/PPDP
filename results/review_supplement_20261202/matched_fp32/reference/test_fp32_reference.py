"""Literal bit fixtures catch wrong tie handling, carry and subnormal packing."""
import unittest

from generate_fp32_vectors import fp32


class ExactReferenceTests(unittest.TestCase):
    def test_hand_derived_raw_bit_results(self):
        fixtures = [
            (1, 0x3FC00000, 0x3FA00000, 0x40300000),
            (1, 0x3F800000, 0x33800000, 0x3F800000),
            (1, 0x3F800001, 0x33800000, 0x3F800002),
            (1, 0x3FFFFFFF, 0x33800000, 0x40000000),
            (1, 0x3F800001, 0xBF800000, 0x34000000),
            (1, 0x3F800000, 0xBF800000, 0x00000000),
            (1, 0x00800000, 0x80800001, 0x80000001),
            (1, 0x7F7FFFFF, 0x7F7FFFFF, 0x7F800000),
            (3, 0x3FC00000, 0x3FC00000, 0x40100000),
            (3, 0x3F800001, 0x3FC00000, 0x3FC00002),
            (3, 0x3F800003, 0x3FC00000, 0x3FC00004),
            (3, 0x00800000, 0x3F000000, 0x00400000),
            (3, 0x00000001, 0x3F000000, 0x00000000),
            (3, 0x00000003, 0x3F000000, 0x00000002),
            (3, 0x80000000, 0x3F800000, 0x80000000),
        ]
        for op, a, b, want in fixtures:
            with self.subTest(op=op, a=f'{a:08x}', b=f'{b:08x}'):
                self.assertEqual(fp32(op, a, b), want)


if __name__ == '__main__':
    unittest.main()
