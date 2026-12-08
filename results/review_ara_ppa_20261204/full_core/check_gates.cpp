#define main addmul_power_driver
#include "gate_engine.cpp"
#undef main

namespace {
uint32_t encode_integer(int value) {
  if (value == 0) return 0;
  const uint32_t magnitude = value < 0 ? -value : value;
  const int exponent = 31 - __builtin_clz(magnitude);
  const int regime = exponent / 4;
  const int fraction_bits = 27 - regime;
  const uint32_t regime_bits = ((1u << (regime + 1)) - 1) << (30 - regime);
  const uint32_t fraction = (magnitude - (1u << exponent)) << (fraction_bits - exponent);
  const uint32_t bits = regime_bits | ((exponent % 4) << fraction_bits) | fraction;
  return value < 0 ? 0u - bits : bits;
}

struct Probe {
  int op, lanes, seed;
  std::array<int, 4> a, b;
};

int full_probe(const char *description) {
  std::ifstream input(description);
  Circuit circuit(input, 0);
  std::vector<Probe> probes;
  for (int op : {1, 3, 5, 11}) {
    for (int lanes = 1; lanes <= 4; ++lanes) {
      probes.push_back({op, lanes, op == 11 ? 7 : 0, {3, -127, 31, 15}, {3, 127, -63, 15}});
      probes.push_back({op, lanes, op == 11 ? -65 : 0, {127, 1, -49, 255}, {127, 2, -63, 255}});
    }
  }
  for (const char *port : {"io_Isposit", "io_Outposit"}) circuit.drive(port, 1);
  circuit.drive("io_float_posit", 0);
  circuit.drive("io_float_mode", 3);
  circuit.drive("io_src_posit_width", 32);
  circuit.drive("io_dst_posit_width", 32);
  for (int lane = 0; lane < 4; ++lane) {
    circuit.drive("io_float_i_" + std::to_string(lane), 0);
    circuit.drive("io_float_i2_" + std::to_string(lane), 0);
  }
  size_t sent = 0, retired = 0;
  std::map<int, int> word_count, mismatches;
  for (int edge = -6; retired < probes.size() && edge < 160; ++edge) {
    const Probe &p = probes[std::min(sent, probes.size() - 1)];
    const bool offering = edge >= 0 && sent < probes.size();
    const bool accepting = edge % 5 != 2;
    circuit.drive("clock", 0);
    circuit.drive("reset", edge < 0);
    circuit.drive("io_out_ready", accepting);
    circuit.drive("io_in_valid", offering);
    circuit.drive("io_in_tag", sent + 1);
    circuit.drive("io_op", p.op);
    circuit.drive("io_vector_size", p.lanes);
    circuit.drive("io_posit_i3", encode_integer(p.seed));
    for (int lane = 0; lane < 4; ++lane) {
      const auto suffix = std::to_string(lane);
      circuit.drive("io_posit_i1_" + suffix, encode_integer(p.a[lane]));
      circuit.drive("io_posit_i2_" + suffix, encode_integer(p.b[lane]));
    }
    circuit.settle();
    if (edge >= 0 && accepting && circuit.read("io_out_valid")) {
      const Probe &q = probes.at(retired);
      if (retired >= sent || circuit.read("io_out_tag") != retired + 1 ||
          circuit.read("io_out_op") != q.op) {
        throw std::runtime_error("full-core tag/opcode mismatch");
      }
      const auto check = [&](const std::string &port, int value) {
        const uint32_t expected = encode_integer(value);
        const uint32_t actual = circuit.read(port);
        ++word_count[q.op];
        if (actual != expected) {
          ++mismatches[q.op];
          std::cout << "MISMATCH op=" << q.op << " tag=" << retired + 1 << " port=" << port
                    << " expected=0x" << std::hex << expected << " actual=0x" << actual << std::dec << '\n';
        }
      };
      if (q.op == 5 || q.op == 11) {
        int sum = q.seed;
        for (int lane = 0; lane < q.lanes; ++lane) sum += q.a[lane] * q.b[lane];
        check("io_posit_dot_o", sum);
      } else {
        for (int lane = 0; lane < q.lanes; ++lane) {
          check("io_posit_o_" + std::to_string(lane),
                q.op == 1 ? q.a[lane] + q.b[lane] : q.a[lane] * q.b[lane]);
        }
      }
      ++retired;
    }
    if (offering && circuit.read("io_in_ready")) ++sent;
    circuit.drive("clock", 1);
    circuit.settle();
  }
  if (retired != probes.size()) throw std::runtime_error("full-core gate completion timeout");
  int errors = 0;
  for (const auto &[op, count] : word_count) {
    std::cout << "OP " << op << " words=" << count << " mismatches=" << mismatches[op] << '\n';
    errors += mismatches[op];
  }
  return errors != 0;
}
}  // namespace

int main(int argc, char **argv) {
  if (argc != 2) return 2;
  try {
    return full_probe(argv[1]);
  } catch (const std::exception &error) {
    std::cerr << error.what() << '\n';
    return 2;
  }
}
