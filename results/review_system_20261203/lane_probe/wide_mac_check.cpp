#include "VPvuTop.h"
#include "softposit.h"
#include <array>
#include <cstdint>
#include <iostream>
#include <random>

namespace {
constexpr unsigned lanes = DFPVU_TEST_LANES;
static_assert(lanes == 8 || lanes == 16);
constexpr uint32_t nar = 0x80000000u;

void tick(VPvuTop& dut) {
  dut.clock = 1;
  dut.eval();
  dut.clock = 0;
  dut.eval();
}

void drive(VPvuTop& dut, const std::array<uint32_t, lanes>& a,
           const std::array<uint32_t, lanes>& b) {
#define SET_OPERANDS(i)                         \
  dut.io_posit_i1_##i = a[i];                   \
  dut.io_posit_i2_##i = b[i];                   \
  dut.io_float_i_##i = 0;                      \
  dut.io_float_i2_##i = 0
  SET_OPERANDS(0); SET_OPERANDS(1); SET_OPERANDS(2); SET_OPERANDS(3);
  SET_OPERANDS(4); SET_OPERANDS(5); SET_OPERANDS(6); SET_OPERANDS(7);
#if DFPVU_TEST_LANES == 16
  SET_OPERANDS(8); SET_OPERANDS(9); SET_OPERANDS(10); SET_OPERANDS(11);
  SET_OPERANDS(12); SET_OPERANDS(13); SET_OPERANDS(14); SET_OPERANDS(15);
#endif
#undef SET_OPERANDS
}
}

int main() {
  VPvuTop dut;
  dut.clock = 0;
  dut.reset = 1;
  dut.io_in_valid = 0;
  dut.io_out_ready = 1;
  dut.io_in_tag = 0;
  dut.io_posit_i3 = 0;
  dut.io_op = 5;
  dut.io_Isposit = 1;
  dut.io_Outposit = 1;
  dut.io_float_posit = 0;
  dut.io_float_mode = 3;
  dut.io_src_posit_width = 32;
  dut.io_dst_posit_width = 32;
  dut.io_vector_size = 0;
  drive(dut, {}, {});
  dut.eval();
  tick(dut);
  tick(dut);
  dut.reset = 0;

  std::mt19937 random(0x5e1ec708);
  constexpr uint32_t edge[] = {0, 1, 0x7fffffffu, 0x80000001u, 0xffffffffu,
                               0x40000000u, 0xc0000000u, nar};
  unsigned checked = 0;
  for (unsigned op : {5, 11}) {
    for (unsigned selector = 0; selector < 8; ++selector) {
      const unsigned active = selector == 0 ? lanes : selector;
      for (unsigned sample = 0; sample < 128; ++sample) {
        std::array<uint32_t, lanes> a{}, b{};
        const uint32_t accumulator = op == 11 ? uint32_t(random()) : 0;
        uint32_t expected = accumulator;
        for (unsigned lane = 0; lane < lanes; ++lane) {
          if (lane >= active) {
            a[lane] = nar;
            b[lane] = edge[5];
            continue;
          }
          a[lane] = sample < 8 ? edge[(sample + lane) % 8] : random();
          b[lane] = sample < 8 ? edge[(sample + 2 * lane + 3) % 8] : random();
          expected = p32_mulAdd(posit32_t{a[lane]}, posit32_t{b[lane]}, posit32_t{expected}).v;
        }
        const unsigned tag = checked + 1;
        drive(dut, a, b);
        dut.io_op = op;
        dut.io_vector_size = selector;
        dut.io_posit_i3 = accumulator;
        dut.io_in_tag = tag;
        dut.io_in_valid = 1;
        bool accepted = false;
        bool retired = false;
        for (unsigned cycle = 0; cycle < 64 && !retired; ++cycle) {
          dut.io_out_ready = (cycle % 5) >= 2;
          dut.eval();
          const bool take = dut.io_in_valid && dut.io_in_ready;
          if (dut.io_out_valid && dut.io_out_ready) {
            if (!accepted || dut.io_out_tag != tag || dut.io_out_op != op ||
                dut.io_posit_dot_o != expected) {
              std::cerr << "Mismatch on tag " << tag << " op " << op
                        << " selector " << selector << " expected 0x" << std::hex
                        << expected << " got 0x" << dut.io_posit_dot_o << '\n';
              return 1;
            }
            retired = true;
          }
          tick(dut);
          if (take) {
            accepted = true;
            dut.io_in_valid = 0;
          }
        }
        if (!retired) return 2;
        ++checked;
      }
    }
  }
  dut.final();
  std::cout << "lanes=" << lanes << " cases=" << checked << " mismatches=0\n";
}
