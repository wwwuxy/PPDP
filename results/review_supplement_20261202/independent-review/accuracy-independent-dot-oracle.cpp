#define main unused_standalone_validator_main
#include "/home/wuxinyu/research/DFPVU/tools/validate_p32_fma_reference.cpp"
#undef main

uint32_t encode_f32_integer(uint32_t raw) {
  const uint32_t magnitude_bits = raw & 0x7fffffff;
  if (magnitude_bits == 0) return 0;
  if (magnitude_bits >= 0x7f800000) return kNaR;
  const unsigned exponent = magnitude_bits >> 23;
  const unsigned fraction = magnitude_bits & 0x7fffff;
  const unsigned significand = fraction | (exponent ? 0x800000 : 0);
  const unsigned shift = exponent ? exponent + 90 : 91;
  const uint32_t packed = round_positive(UInt(significand) << shift);
  return raw >> 31 ? uint32_t(0) - packed : packed;
}
extern "C" void review_dot_p32(const uint32_t* a, const uint32_t* b,
                                uint32_t* out, size_t n, size_t k) {
  for (size_t row = 0; row < n; ++row) {
    uint32_t accumulator = 0;
    for (size_t j = 0; j < k; ++j)
      accumulator = exact_fma(encode_f32_integer(a[row*k+j]),
                              encode_f32_integer(b[row*k+j]), accumulator);
    out[row] = accumulator;
  }
}
