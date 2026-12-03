// Integer-only Posit32/es2 FMA cross-check; link the reference library to inspect.
// Build: c++ -std=c++17 -O2 -I<Boost include> -I<SoftPosit/source/include>
//        tools/validate_p32_fma_reference.cpp <libsoftposit-ref.a> -o validator
// Rounding: https://posithub.org/docs/posit_standard-2.pdf, section 4.1.
#include <boost/multiprecision/cpp_int.hpp>

#include <array>
#include <cstdint>
#include <iomanip>
#include <iostream>
#include <random>
#include <stdexcept>
#include <string>
#include <vector>

#include "softposit.h"

namespace {
using UInt = boost::multiprecision::uint512_t;
constexpr uint32_t kNaR = UINT32_C(0x80000000);
constexpr uint32_t kMaxPos = UINT32_C(0x7fffffff);
constexpr int kUnitExponent = -240;

struct Decoded {
  uint64_t significand;
  int exponent;
};

// Decode a positive raw 32- or 33-bit encoding as significand * 2^exponent.
// Missing exponent bits are zero, including the unterminated maxpos regime.
Decoded decode_positive(uint64_t raw, int width) {
  if (raw == 0) return {0, 0};
  int bit = width - 2;
  const bool regime_bit = (raw >> bit) & 1;
  int run = 0;
  while (bit >= 0 && bool((raw >> bit) & 1) == regime_bit) {
    ++run;
    --bit;
  }
  const int regime = regime_bit ? run - 1 : -run;
  --bit;  // Skip the regime terminator, if present.
  int exponent = 0;
  for (int index = 0; index < 2; ++index, --bit) {
    exponent = 2 * exponent + (bit >= 0 ? ((raw >> bit) & 1) : 0);
  }
  const int fraction_bits = bit < 0 ? 0 : bit + 1;
  const uint64_t implicit = UINT64_C(1) << fraction_bits;
  return {implicit | (raw & (implicit - 1)),
          4 * regime + exponent - fraction_bits};
}

UInt units(Decoded value) {
  return UInt(value.significand) << (value.exponent - kUnitExponent);
}

uint32_t magnitude(uint32_t raw) { return raw >> 31 ? uint32_t(0) - raw : raw; }

uint32_t round_positive(const UInt& exact) {
  if (exact == 0) return 0;
  if (exact <= units(decode_positive(1, 32))) return 1;
  if (exact >= units(decode_positive(kMaxPos, 32))) return kMaxPos;
  uint32_t lower = 1, upper = kMaxPos;
  while (upper - lower > 1) {
    const uint32_t middle = lower + (upper - lower) / 2;
    if (units(decode_positive(middle, 32)) <= exact) lower = middle;
    else upper = middle;
  }
  if (exact == units(decode_positive(lower, 32))) return lower;
  // The standard uses the virtual (n+1)-bit U1 encoding, which differs from
  // the absolute midpoint where the 32-bit format omits exponent bits.
  const UInt threshold = units(decode_positive((uint64_t(lower) << 1) | 1, 33));
  return exact < threshold || (exact == threshold && (lower & 1) == 0)
             ? lower : upper;
}

uint32_t exact_fma(uint32_t a, uint32_t b, uint32_t c) {
  if (a == kNaR || b == kNaR || c == kNaR) return kNaR;
  const Decoded da = decode_positive(magnitude(a), 32);
  const Decoded db = decode_positive(magnitude(b), 32);
  const Decoded dc = decode_positive(magnitude(c), 32);
  // The largest magnitude is 2^240 + 2^120, below 2^481 in these units.
  UInt product = UInt(da.significand) * db.significand;
  product <<= da.exponent + db.exponent - kUnitExponent;
  const UInt accumulator = units(dc);
  bool negative = ((a ^ b) >> 31) != 0;
  UInt result;
  if (negative == bool(c >> 31)) result = product + accumulator;
  else if (product >= accumulator) result = product - accumulator;
  else {
    result = accumulator - product;
    negative = (c >> 31) != 0;
  }
  const uint32_t rounded = round_positive(result);
  return negative ? uint32_t(0) - rounded : rounded;
}

void check_independent_anchors() {
  const std::array<std::array<uint32_t, 4>, 6> cases{{
      {{0x2c000000, 0xe8700000, 0xf964c614, 0xf1104c61}},
      {{0xefe80000, 0x19f80000, 0xf1104c61, 0xf0f7dd21}},
      {{0x49a13fd1, 0x4d7ab15b, 0xa7e323e1, 0x003b304b}},
      {{0x40000000, 0xc0000000, 0x40000000, 0x00000000}},
      {{0x00000001, 0x00000001, 0x00000000, 0x00000001}},
      {{0x80000000, 0x00000000, 0x00000000, 0x80000000}},
  }};
  for (const auto& test : cases) {
    if (exact_fma(test[0], test[1], test[2]) != test[3])
      throw std::runtime_error("independent integer-oracle anchor failed");
  }
  // At the exponent-truncation boundary, these are virtual-encoding ties.
  if (round_positive(UInt(1) << 122) != 2 ||
      round_positive(UInt(1) << 358) != 0x7ffffffe)
    throw std::runtime_error("standard section 4.1 threshold anchor failed");
}

struct Group {
  const char* name;
  uint64_t checked = 0;
  uint64_t mismatches = 0;
};

void compare(Group& group, uint32_t a, uint32_t b, uint32_t c) {
  const uint32_t expected = exact_fma(a, b, c);
  const posit32_t pa{a}, pb{b}, pc{c};
  const uint32_t actual = p32_mulAdd(pa, pb, pc).v;
  ++group.checked;
  if (actual == expected) return;
  if (group.mismatches < 4) {
    std::cout << "mismatch group=" << group.name << std::hex << std::setfill('0')
              << " A=0x" << std::setw(8) << a << " B=0x" << std::setw(8) << b
              << " C=0x" << std::setw(8) << c << " integer=0x" << std::setw(8)
              << expected << " linked=0x" << std::setw(8) << actual << std::dec
              << '\n';
  }
  ++group.mismatches;
}

uint64_t argument_value(const std::string& value) {
  if (value.empty() || value.front() == '-') throw std::runtime_error("invalid unsigned argument");
  size_t consumed = 0;
  const auto parsed = std::stoull(value, &consumed, 0);
  if (consumed != value.size()) throw std::runtime_error("invalid unsigned argument");
  return parsed;
}
}  // namespace

int main(int argc, char** argv) {
  try {
    uint64_t samples = 100000, seed = UINT64_C(0x20261202);
    for (int index = 1; index < argc; ++index) {
      const std::string option(argv[index]);
      if (option == "--help") {
        std::cout << "usage: validator [--samples N] [--seed N]\n"
                     "N cases each of fraction-rich and uniform raw inputs; "
                     "known tuples and range boundaries always run.\n";
        return 0;
      }
      if ((option != "--samples" && option != "--seed") || index + 1 == argc)
        throw std::runtime_error("usage: validator [--samples N] [--seed N]");
      const auto value = argument_value(argv[++index]);
      if (option == "--samples") samples = value;
      else seed = value;
    }
    check_independent_anchors();
    std::array<Group, 4> groups{{{"known"}, {"boundaries"},
                                {"random_fraction"}, {"random_raw"}}};
    for (const auto& tuple : std::array<std::array<uint32_t, 3>, 7>{{
             {{0xf2e00000, 0xfd070000, 0x00000000}},
             {{0x1f580000, 0xf2800000, 0x0090a200}},
             {{0x2c000000, 0xe8700000, 0xf964c614}},
             {{0xefe80000, 0x19f80000, 0xf1104c61}},
             {{0x49a13fd1, 0x4d7ab15b, 0xa7e323e1}},
             {{0x7ffffffe, 0x50000000, 0x00000000}},
             {{0x80000002, 0x50000000, 0x00000000}},
         }}) compare(groups[0], tuple[0], tuple[1], tuple[2]);

    std::vector<uint32_t> boundaries{0, kNaR};
    for (uint32_t positive : {1u, 2u, 3u, 4u, 7u, 8u, 0x0fffffffu,
                             0x10000000u, 0x30000000u, 0x3fffffffu, 0x40000000u,
                             0x40000001u, 0x48000000u, 0x50000000u, 0x7ffffff8u, 0x7ffffffcu,
                             0x7ffffffdu, 0x7ffffffeu, 0x7fffffffu}) {
      boundaries.push_back(positive);
      boundaries.push_back(uint32_t(0) - positive);
    }
    for (uint32_t a : boundaries)
      for (uint32_t b : boundaries)
        for (uint32_t c : boundaries) compare(groups[1], a, b, c);

    std::mt19937_64 random(seed);
    auto fraction_raw = [&]() {
      const uint32_t positive = 0x30000000u + (uint32_t(random()) & 0x1fffffffu);
      return random() & 1 ? uint32_t(0) - positive : positive;
    };
    for (uint64_t sample = 0; sample < samples; ++sample) {
      uint32_t a = fraction_raw(), b = fraction_raw(), c = fraction_raw();
      if (sample % 4 == 0) c = uint32_t(0) - exact_fma(a, b, 0);
      if (sample % 4 == 1) c = 0;
      if (sample % 4 == 3) { a &= 0xffff0000u; b &= 0xffff0000u; }
      compare(groups[2], a, b, c);
      // Name evaluations explicitly: argument evaluation order is unspecified.
      a = uint32_t(random()); b = uint32_t(random()); c = uint32_t(random());
      compare(groups[3], a, b, c);
    }
    uint64_t checked = 0, mismatches = 0;
    std::cout << "seed=0x" << std::hex << seed << std::dec
              << " samples_per_random_group=" << samples << '\n';
    for (const Group& group : groups) {
      std::cout << "group=" << group.name << " checked=" << group.checked
                << " mismatches=" << group.mismatches << '\n';
      checked += group.checked; mismatches += group.mismatches;
    }
    std::cout << "total_checked=" << checked << " mismatches=" << mismatches << '\n';
    return mismatches == 0 ? 0 : 1;
  } catch (const std::exception& error) {
    std::cerr << error.what() << '\n';
    return 2;
  }
}
