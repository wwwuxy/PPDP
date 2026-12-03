// Private software-only adapter; no project/shared reference source is modified.
#define main unused_standalone_validator_main
#include "../../../tools/validate_p32_fma_reference.cpp"
#undef main

extern "C" {
void encode_f32_integer_reference(const uint32_t* in, uint32_t* out, size_t n) {
  for (size_t i = 0; i < n; ++i) {
    const uint32_t raw = in[i], mag = raw & 0x7fffffff;
    if (!mag) { out[i] = 0; continue; }
    if (mag >= 0x7f800000) { out[i] = kNaR; continue; }
    const unsigned e = mag >> 23;
    const unsigned sig = (mag & 0x7fffff) | (e ? 0x800000 : 0);
    const uint32_t rounded = round_positive(UInt(sig) << (e ? e+90 : 91));
    out[i] = raw >> 31 ? uint32_t(0)-rounded : rounded;
  }
}
uint32_t round_integer_reference(const char* magnitude_hex, bool negative) {
  const uint32_t rounded = round_positive(UInt(magnitude_hex));
  return negative ? uint32_t(0)-rounded : rounded;
}
}
