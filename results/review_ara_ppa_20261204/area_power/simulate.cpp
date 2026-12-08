#include <algorithm>
#include <array>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <map>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
constexpr uint8_t unknown = 2;
constexpr int half_period_ps = 22500;

struct Gate {
  int output;
  std::vector<int> inputs;
  std::string table;
};

struct FlipFlop {
  int data, clock, reset_n, q, qn;
  uint8_t previous_clock = unknown;
  uint8_t state = unknown;
};

struct Activity {
  uint64_t high_ps = 0, unknown_ps = 0, transitions = 0;
  uint8_t previous = unknown;
};

class Circuit {
 public:
  Circuit(std::istream &input, uint8_t initialization) {
    size_t net_count, gate_count, flop_count, port_count;
    input >> net_count >> gate_count >> flop_count >> port_count;
    values_.assign(net_count, unknown);
    activity_.resize(net_count);
    gates_.resize(gate_count);
    flops_.resize(flop_count);
    values_.at(0) = 0;
    values_.at(1) = 1;
    values_.at(unknown) = initialization;
    for (auto &gate : gates_) {
      size_t count;
      input >> gate.output >> gate.table >> count;
      gate.inputs.resize(count);
      for (int &net : gate.inputs) input >> net;
    }
    for (auto &flop : flops_) {
      input >> flop.data >> flop.clock >> flop.reset_n >> flop.q >> flop.qn;
      flop.state = initialization;
      if (flop.q >= 0) values_[flop.q] = initialization;
      if (flop.qn >= 0) {
        values_[flop.qn] = initialization == unknown ? unknown : 1 - initialization;
      }
    }
    for (size_t index = 0; index < port_count; ++index) {
      std::string name;
      size_t width;
      input >> name >> width;
      auto &bits = ports_[name];
      bits.resize(width);
      for (int &net : bits) input >> net;
    }
    if (!input) throw std::runtime_error("incomplete circuit description");
  }

  void drive(const std::string &port, uint32_t value) {
    const auto &bits = ports_.at(port);
    for (size_t bit = 0; bit < bits.size(); ++bit) {
      values_[bits[bit]] = (value >> bit) & 1;
    }
  }

  uint32_t read(const std::string &port) const {
    const auto &bits = ports_.at(port);
    uint32_t value = 0;
    for (size_t bit = 0; bit < bits.size(); ++bit) {
      const auto logic = values_[bits[bit]];
      if (logic == unknown) throw std::runtime_error("unknown sampled on " + port);
      value |= uint32_t(logic) << bit;
    }
    return value;
  }

  bool has_port(const std::string &port) const { return ports_.count(port) != 0; }

  void settle() {
    evaluate_gates();
    for (auto &flop : flops_) {
      const auto clock = values_[flop.clock];
      const auto reset_n = values_[flop.reset_n];
      if (reset_n == 0) {
        flop.state = 0;
      } else if (flop.previous_clock == 0 && clock == 1) {
        const auto data = values_[flop.data];
        flop.state = reset_n == 1 || data == 0 ? data : unknown;
      }
      flop.previous_clock = clock;
    }
    for (const auto &flop : flops_) {
      if (flop.q >= 0) values_[flop.q] = flop.state;
      if (flop.qn >= 0) {
        values_[flop.qn] = flop.state == unknown ? unknown : 1 - flop.state;
      }
    }
    evaluate_gates();
  }

  void sample(bool measure) {
    for (size_t net = 0; net < values_.size(); ++net) {
      const auto value = values_[net];
      auto &activity = activity_[net];
      if (measure) {
        activity.high_ps += value == 1 ? half_period_ps : 0;
        activity.unknown_ps += value == unknown ? half_period_ps : 0;
        activity.transitions += value != unknown && activity.previous != unknown &&
                                value != activity.previous;
      }
      activity.previous = value;
    }
  }

  void save_activity(std::ostream &output) const {
    for (const auto &activity : activity_) {
      output << activity.high_ps << ' ' << activity.unknown_ps << ' '
             << activity.transitions << '\n';
    }
  }

 private:
  void evaluate_gates() {
    for (const auto &gate : gates_) {
      unsigned address = 0;
      for (const int net : gate.inputs) address = 3 * address + values_[net];
      values_[gate.output] = gate.table[address] - '0';
    }
  }

  std::vector<uint8_t> values_;
  std::vector<Gate> gates_;
  std::vector<FlipFlop> flops_;
  std::vector<Activity> activity_;
  std::map<std::string, std::vector<int>> ports_;
};

struct Transaction {
  uint32_t opcode;
  std::array<uint32_t, 4> lhs, rhs, expected;
};

std::vector<Transaction> load_rows(std::istream &input) {
  std::vector<Transaction> rows;
  Transaction row;
  input >> std::hex;
  while (input >> row.opcode) {
    for (auto *words : {&row.lhs, &row.rhs, &row.expected}) {
      for (auto &word : *words) input >> word;
    }
    if (!input || (row.opcode != 1 && row.opcode != 3 && row.opcode != 7 && row.opcode != 8)) {
      throw std::runtime_error("invalid arithmetic transaction");
    }
    rows.push_back(row);
  }
  if (!input.eof() || rows.empty()) throw std::runtime_error("invalid workload");
  return rows;
}

int run(const char *description, const char *workload, const char *statistics,
        uint8_t initialization) {
  std::ifstream circuit_file(description), workload_file(workload);
  Circuit circuit(circuit_file, initialization);
  const auto rows = load_rows(workload_file);
  const bool exchange = circuit.has_port("mode");
  const std::string valid = exchange ? "valid" : "io_in_valid";
  const std::string ready_in = exchange ? "ready_in" : "io_in_ready";
  const std::string tag = exchange ? "tag" : "io_in_tag";
  const std::string valid_out = exchange ? "valid_out" : "io_out_valid";
  const std::string tag_out = exchange ? "tag_out" : "io_out_tag";
  const std::string op_out = exchange ? "op_out" : "io_out_op";
  std::vector<int> accepted_edges;
  size_t retired = 0;
  int cycles = 0, minimum_latency = 1000000, maximum_latency = 0;
  int input_stalls = 0;
  size_t add_count = 0, mul_count = 0, exchange_count = 0;
  circuit.drive(exchange ? "ready_out" : "io_out_ready", 1);
  circuit.drive(exchange ? "lanes" : "io_vector_size", 4);
  const Transaction zero{1, {}, {}, {}};
  const int reset_cycles = 6;
  for (int edge = -reset_cycles; retired != rows.size(); ++edge) {
    if (edge > int(rows.size()) + 100) throw std::runtime_error("completion timeout");
    const bool running = edge >= 0;
    const bool offering = running && accepted_edges.size() < rows.size();
    const auto &row = offering ? rows[accepted_edges.size()] : running ? rows.back() : zero;
    circuit.drive("reset", !running);
    circuit.drive("clock", 0);
    circuit.drive(valid, offering);
    circuit.drive(tag, offering ? accepted_edges.size() + 1 : 0);
    if (exchange) {
      static const std::map<uint32_t, int> modes{{1, 0}, {3, 1}, {7, 2}, {8, 3}};
      circuit.drive("mode", modes.at(row.opcode));
    } else {
      circuit.drive("mul", row.opcode == 3);
    }
    for (size_t lane = 0; lane < 4; ++lane) {
      const auto suffix = std::to_string(lane);
      circuit.drive((exchange ? "a" : "io_posit_i1_") + suffix, row.lhs[lane]);
      circuit.drive((exchange ? "b" : "io_posit_i2_") + suffix, row.rhs[lane]);
    }
    circuit.settle();
    circuit.sample(running);
    if (running && circuit.read(valid_out)) {
      if (retired >= accepted_edges.size()) throw std::runtime_error("unexpected result");
      const auto &expected_row = rows[retired];
      const auto expected_op = std::min(expected_row.opcode, 7u);
      if (circuit.read(tag_out) != retired + 1 || circuit.read(op_out) != expected_op) {
        throw std::runtime_error("result tag or opcode mismatch at row " + std::to_string(retired));
      }
      for (size_t lane = 0; lane < 4; ++lane) {
        const std::string result_port = exchange ? (expected_row.opcode == 8 ? "f" : "p") : "io_posit_o_";
        const auto actual = circuit.read(result_port + std::to_string(lane));
        if (actual != expected_row.expected[lane]) {
          std::cerr << "actual=0x" << std::hex << actual << " expected=0x"
                    << expected_row.expected[lane] << std::dec << '\n';
          throw std::runtime_error("result mismatch at row " + std::to_string(retired) +
                                   " lane " + std::to_string(lane));
        }
      }
      const int latency = edge - accepted_edges[retired];
      minimum_latency = std::min(minimum_latency, latency);
      maximum_latency = std::max(maximum_latency, latency);
      add_count += expected_row.opcode == 1;
      mul_count += expected_row.opcode == 3;
      exchange_count += expected_row.opcode >= 7;
      ++retired;
    }
    if (offering) {
      if (circuit.read(ready_in)) accepted_edges.push_back(edge);
      else ++input_stalls;
    }
    circuit.drive("clock", 1);
    circuit.settle();
    circuit.sample(running);
    cycles += running;
  }
  if (accepted_edges.size() != rows.size() || accepted_edges.front() != 0) {
    throw std::runtime_error("unexpected handshake boundary");
  }
  std::ofstream output(statistics);
  output << uint64_t(cycles) * 2 * half_period_ps << '\n';
  circuit.save_activity(output);
  if (!output) throw std::runtime_error("could not save simulated activity");
  std::cout << "{\"cycles\":" << cycles << ",\"transactions\":" << rows.size()
            << ",\"results\":" << 4 * retired << ",\"add_results\":" << 4 * add_count
            << ",\"mul_results\":" << 4 * mul_count << ",\"conversion_results\":" << 4 * exchange_count
            << ",\"min_latency_edges\":" << minimum_latency
            << ",\"max_latency_edges\":" << maximum_latency
            << ",\"input_stalls\":" << input_stalls
            << ",\"mismatches\":0,\"duration_ps\":"
            << uint64_t(cycles) * 2 * half_period_ps << "}\n";
  return 0;
}
}  // namespace

int main(int argc, char **argv) {
  if (argc != 5) return 2;
  try {
    const std::string initialization = argv[4];
    if (initialization == "zero") return run(argv[1], argv[2], argv[3], 0);
    if (initialization == "one") return run(argv[1], argv[2], argv[3], 1);
    if (initialization == "unknown") return run(argv[1], argv[2], argv[3], unknown);
    return 2;
  } catch (const std::exception &error) {
    std::cerr << error.what() << '\n';
    return 1;
  }
}
