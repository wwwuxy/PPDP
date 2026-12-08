#include "VUpdateProbe.h"

#include <fstream>

#define main reference_tool_main
#include "tools/validate_p32_fma_reference.cpp"
#undef main

namespace {
using Integer = boost::multiprecision::cpp_int;
const Integer kQuireLimit = Integer(1) << 511;
const Integer kQuireNaR = -kQuireLimit;

Integer exact_update(uint32_t a, uint32_t b, const Integer& state) {
  if (a == kNaR || b == kNaR || state == kQuireNaR) return kQuireNaR;
  const auto da = decode_positive(magnitude(a), 32);
  const auto db = decode_positive(magnitude(b), 32);
  Integer product = Integer(da.significand) * db.significand;
  product <<= da.exponent + db.exponent - kUnitExponent;
  if ((a ^ b) >> 31) product = -product;
  Integer sum = state + product;
  return sum >= kQuireLimit || sum <= kQuireNaR ? kQuireNaR : sum;
}

template <typename Words>
void drive_words(Words& port, const Integer& value) {
  Integer bits = value < 0 ? value + 2*kQuireLimit : value;
  for (unsigned i = 0; i < 16; ++i) {
    port[i] = (bits & 0xffffffffu).convert_to<uint32_t>();
    bits >>= 32;
  }
}

template <typename Words>
Integer read_words(const Words& port) {
  Integer value = 0;
  for (int i = 15; i >= 0; --i) {
    value <<= 32;
    value += port[i];
  }
  return value >= kQuireLimit ? value - 2*kQuireLimit : value;
}

void tick(VUpdateProbe& dut) {
  dut.clk_i = 1;
  dut.eval();
  dut.clk_i = 0;
  dut.eval();
}

void check_update(VUpdateProbe& dut, uint32_t a, uint32_t b, uint32_t c, const Integer& state) {
  dut.a_i = a;
  dut.b_i = b;
  dut.p32_i = c;
  drive_words(dut.quire_i, state);
  dut.eval();
  const auto expected = exact_update(a, b, state);
  if (read_words(dut.quire_o) != expected) {
    std::cerr << std::hex << "quire mismatch at a=" << a << " b=" << b << std::dec
              << " state=" << state << " expected=" << expected << " got=" << read_words(dut.quire_o) << '\n';
    throw std::runtime_error("quire state mismatch");
  }
  if (dut.p32_o != exact_fma(a, b, c)) {
    throw std::runtime_error("ordered P32 FMA mismatch");
  }
}
}  // namespace

int main(int argc, char** argv) {
  if (argc != 2) return 2;
  check_independent_anchors();
  VUpdateProbe dut;
  dut.clk_i = 0;
  dut.enable_i = 0;
  dut.clear_i = 0;
  dut.eval();
  const std::array<uint32_t, 15> edges{0, 1, 2, 0xffffffff, 0xfffffffe, 0x7fffffff, 0x7ffffffe,
                                       0x80000001, 0x80000002, kNaR, 0x40000000, 0xc0000000,
                                       0x40000001, 0xbfffffff, 0x2c000000};
  const Integer large_product = Integer(1) << 480;
  const std::array<Integer, 9> states{0, 1, -1, kQuireLimit-1, kQuireNaR+1, kQuireNaR,
                                      large_product, -large_product, Integer(1) << 240};
  unsigned directed = 0;
  for (uint32_t a : edges) {
    for (uint32_t b : edges) {
      for (const auto& state : states) {
        check_update(dut, a, b, edges[directed % edges.size()], state);
        ++directed;
      }
    }
  }
  constexpr unsigned random_cases = 16384;
  std::mt19937_64 generator(0x20261203);
  for (unsigned i = 0; i < random_cases; ++i) {
    Integer state = 0;
    for (unsigned word = 0; word < 8; ++word) {
      state <<= 64;
      state += generator();
    }
    if (state >= kQuireLimit) state -= 2*kQuireLimit;
    const uint32_t a = generator();
    const uint32_t b = generator();
    const uint32_t c = generator();
    check_update(dut, a, b, c, state);
  }

  std::ifstream fixtures(argv[1]);
  if (!fixtures) return 2;
  unsigned chains = 0, chain_terms = 0;
  std::string model;
  unsigned length;
  uint32_t expected_ordered;
  Integer expected_quire;
  while (fixtures >> model >> length >> expected_ordered >> expected_quire) {
    Integer state = 0;
    uint32_t ordered = 0;
    dut.clear_i = 1;
    tick(dut);
    if (read_words(dut.quire_state_o) != 0 || dut.ordered_state_o != 0) return 1;
    dut.clear_i = 0;
    for (unsigned index = 0; index < length; ++index) {
      uint32_t a, b;
      if (!(fixtures >> a >> b)) return 2;
      dut.a_i = a;
      dut.b_i = b;
      if (index % 31 == 0) {
        dut.enable_i = 0;
        tick(dut);
        if (read_words(dut.quire_state_o) != state || dut.ordered_state_o != ordered) return 1;
      }
      dut.enable_i = 1;
      tick(dut);
      state = exact_update(a, b, state);
      ordered = exact_fma(a, b, ordered);
      if (read_words(dut.quire_state_o) != state || dut.ordered_state_o != ordered) return 1;
    }
    if (state != expected_quire || ordered != expected_ordered) return 1;
    std::cout << model << " length=" << length << " full-state bit-exact\n";
    chain_terms += length;
    ++chains;
  }
  dut.final();
  if (chains != 3) return 2;
  std::cout << "directed=" << directed << " randomized=" << random_cases
            << " trace_chains=" << chains << " trace_terms=" << chain_terms << " status=PASS\n";
}
