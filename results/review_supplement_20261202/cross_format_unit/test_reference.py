import unittest
from fractions import Fraction
from reference import p32_value, p32_round, p32_op, f32_op


class ReferenceTests(unittest.TestCase):
    def test_literal_encodings_and_standard_thresholds(self):
        for bits, value in [(0, 0), (0x40000000, 1), (0xc0000000, -1),
                            (0x48000000, 2), (0x30000000, Fraction(1, 4)),
                            (1, Fraction(1, 1 << 120)), (0x7fffffff, 1 << 120)]:
            self.assertEqual(p32_value(bits), value)
            self.assertEqual(p32_round(Fraction(value)), bits)
        self.assertEqual(p32_round(Fraction(1, 1 << 118)), 2)
        self.assertEqual(p32_round(Fraction(1 << 118)), 0x7ffffffe)

    def test_arithmetic_literals(self):
        for op, a, b, want in [(1, 0x40000000, 0x40000000, 0x48000000),
                               (1, 0x40000000, 0xc0000000, 0),
                               (3, 0x48000000, 0x48000000, 0x50000000),
                               (3, 1, 1, 1), (3, 0x80000000, 0, 0x80000000)]:
            self.assertEqual(p32_op(op, a, b), want)

    def test_fp32_rne_literals(self):
        for op,a,b,want in [(1,0x3fc00000,0x3fa00000,0x40300000),
                             (1,0x3f800000,0x33800000,0x3f800000),
                             (1,0x3f800001,0x33800000,0x3f800002),
                             (1,0x3fffffff,0x33800000,0x40000000),
                             (3,0x3fc00000,0x3fc00000,0x40100000),
                             (3,0x3f800001,0x3fc00000,0x3fc00002),
                             (3,0x3f800003,0x3fc00000,0x3fc00004),
                             (3,0x80000000,0x3f800000,0x80000000),
                             (3,3,0x3f000000,2)]:
            self.assertEqual(f32_op(op,a,b),want)


if __name__ == '__main__':
    unittest.main()
