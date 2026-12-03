// Reuse the project's C++ protocol adapter in the isolated builds.
#define main protocol_regression_main
#include "main_pvu_protocol_regression.cpp"
#undef main

int main() {
  VPvuTop dut;
  ProtocolDriver driver(&dut);
  driver.reset();
  constexpr std::array<uint32_t, 10> edges{
      0, 1, 0x7fffffff, 0x80000000, 0x80000001, 0xffffffff,
      0x40000000, 0xc0000000, 0x00800000, 0x55da23ff};
  constexpr std::array<uint32_t, 10> fp_edges{
      0, 1, 0x007fffff, 0x00800000, 0x7f7fffff, 0x7f800000,
      0x7fc00001, 0x80000000, 0xff800000, 0x3f800000};
  uint32_t tag = 1;
  for (uint32_t seed : {1u, 20261203u, 842421u}) {
    std::mt19937 rng(seed);
    for (unsigned mode = 0; mode < 6; ++mode) {
      for (unsigned index = 0; index < 1024; ++index) {
        PvuRequest request = base_request(tag++, 4);
        request.is_posit = mode < 4;
        request.out_posit = mode != 3 && mode != 5;
        request.src_posit_width = mode == 2 ? 16 : 32;
        request.dst_posit_width = mode == 1 ? 16 : 32;
        request.vector_size = index % 5;  // 0->maximum, 1..4->active prefix.
        for (size_t lane = 0; lane < kLanes; ++lane) {
          request.posit_i1[lane] = index < 100 ? edges[index / 10] : rng();
          request.posit_i2[lane] = index < 100 ? edges[index % 10] : rng();
          request.float_i[lane] = index < 100 ? fp_edges[index / 10] : rng();
          request.float_i2[lane] = index < 100 ? fp_edges[index % 10] : rng();
        }
        driver.send(request);
        unsigned delay = 0;
        while (!driver.out_valid()) {
          if (++delay > 32) throw std::runtime_error("division timed out");
          driver.advance();
        }
        const PvuResponse result = driver.response();
        for (unsigned stall = 0; stall < index % 4; ++stall) {
          driver.advance();
          const PvuResponse held = driver.response();
          if (!driver.out_valid() || held.tag != result.tag || held.op != result.op ||
              held.posit != result.posit || held.floating != result.floating) {
            throw std::runtime_error("division response changed under backpressure");
          }
        }
        const PvuResponse retired = driver.recv();
        if (retired.tag != request.tag || retired.op != 4 || driver.out_valid()) {
          throw std::runtime_error("division response protocol mismatch");
        }
        std::cout << seed << ',' << mode << ',' << index << ',' << delay;
        for (size_t lane = 0; lane < kLanes; ++lane) {
          const size_t prefix = request.vector_size ? request.vector_size : kLanes;
          if (lane >= prefix && (retired.posit[lane] || retired.floating[lane])) {
            throw std::runtime_error("division inactive outputs must be zero");
          }
          std::cout << ',' << hex32(retired.posit[lane]) << ',' << hex64(retired.floating[lane]);
        }
        std::cout << '\n';
      }
    }
  }
}
