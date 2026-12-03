// Isolated software numeric comparison. This file does not implement DFPVU RTL.
#include <cfenv>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <limits>
#if defined(__SSE__)
#include <xmmintrin.h>
#endif
#include "softposit.h"

static_assert(std::numeric_limits<float>::is_iec559 && sizeof(float) == 4);
static_assert(std::numeric_limits<double>::digits >= 53);

namespace {
// Every decoded value has at most 29 significant bits, so binary64 holds it
// exactly. ldexp changes only its exponent; comparisons below have no rounding.
double positive_posit(uint64_t raw, int width) {
  if (!raw) return 0;
  int bit = width - 2;
  const bool regime_sign = (raw >> bit) & 1;
  int run = 0;
  while (bit >= 0 && bool((raw >> bit) & 1) == regime_sign) {
    ++run;
    --bit;
  }
  const int regime = regime_sign ? run - 1 : -run;
  --bit;
  int exponent = 0;
  for (int i = 0; i < 2; ++i, --bit)
    exponent = exponent * 2 + (bit >= 0 ? ((raw >> bit) & 1) : 0);
  const int fracbits = bit < 0 ? 0 : bit + 1;
  const uint64_t implicit = UINT64_C(1) << fracbits;
  return std::ldexp(double(implicit | (raw & (implicit - 1))),
                    4 * regime + exponent - fracbits);
}

uint32_t encode_posit(uint32_t bits) {
  const bool negative = bits >> 31;
  const uint32_t mag = bits & 0x7fffffff;
  if (!mag) return 0;
  if (mag >= 0x7f800000) return 0x80000000;
  const uint32_t exponent = mag >> 23;
  const uint32_t sig = (mag & 0x7fffff) | (exponent ? 0x800000 : 0);
  const double value = std::ldexp(double(sig), exponent ? int(exponent) - 150 : -149);
  uint32_t rounded;
  if (value <= positive_posit(1, 32)) rounded = 1;
  else if (value >= positive_posit(0x7fffffff, 32)) rounded = 0x7fffffff;
  else {
    uint32_t lo = 1, hi = 0x7fffffff;
    while (hi - lo > 1) {
      const uint32_t mid = lo + (hi - lo) / 2;
      if (positive_posit(mid, 32) <= value) lo = mid;
      else hi = mid;
    }
    // Posit Standard 2022 section 4.1: virtual n+1-bit threshold U1.
    const double threshold = positive_posit((uint64_t(lo) << 1) | 1, 33);
    rounded = value < threshold || (value == threshold && !(lo & 1)) ? lo : hi;
  }
  return negative ? uint32_t(0) - rounded : rounded;
}
}  // namespace

extern "C" {
unsigned accuracy_init() {
  std::fesetround(FE_TONEAREST);
#if defined(__SSE__)
  _mm_setcsr(_mm_getcsr() & ~(unsigned(1 << 15) | unsigned(1 << 6)));
  return _mm_getcsr();
#elif defined(__aarch64__)
  uint64_t fpcr;
  asm volatile("mrs %0, fpcr" : "=r"(fpcr));
  // FZ and FZ16 disabled: preserve binary32/binary16 subnormal arithmetic.
  fpcr &= ~((UINT64_C(1) << 24) | (UINT64_C(1) << 19));
  asm volatile("msr fpcr, %0" : : "r"(fpcr));
  asm volatile("mrs %0, fpcr" : "=r"(fpcr));
  return unsigned(fpcr);
#else
#error "Add and validate a gradual-underflow floating environment for this target"
#endif
}

void encode_p32(const uint32_t* input, uint32_t* output, size_t n) {
  for (size_t i = 0; i < n; ++i) output[i] = encode_posit(input[i]);
}

void dot_f32(const float* a, const float* b, float* output, size_t n, size_t k) {
  for (size_t row = 0; row < n; ++row) {
    float accumulator = 0.0f;
    for (size_t j = 0; j < k; ++j)
      accumulator = std::fma(a[row * k + j], b[row * k + j], accumulator);
    output[row] = accumulator;
  }
}

void dot_p32(const uint32_t* a, const uint32_t* b, uint32_t* raw_output,
             double* output, size_t n, size_t k) {
  for (size_t row = 0; row < n; ++row) {
    posit32_t accumulator{0};
    for (size_t j = 0; j < k; ++j)
      accumulator = p32_mulAdd(posit32_t{a[row * k + j]},
                               posit32_t{b[row * k + j]}, accumulator);
    const uint32_t bits = accumulator.v;
    raw_output[row] = bits;
    if (bits == 0x80000000) output[row] = std::numeric_limits<double>::quiet_NaN();
    else output[row] = (bits >> 31 ? -1 : 1) *
        positive_posit(bits >> 31 ? uint32_t(0) - bits : bits, 32);
  }
}
}
