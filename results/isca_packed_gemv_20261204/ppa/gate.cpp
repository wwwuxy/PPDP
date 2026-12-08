// Reuse the Liberty truth-table evaluator and activity recorder from the review.
#define main prior_simulator_main
#include "liberty_simulator.inc"
#undef main

#include <deque>
#include <iomanip>
#include <limits>
#include <sstream>

namespace {
using Words = std::array<uint32_t, 4>;
struct Sample {
  uint32_t valid = 0, tag_or_direction = 0, seed = 0;
  Words left{}, right{}, expected{};
};

void drive_words(Circuit &gate, const std::string &port, const Words &words) {
  for (size_t lane = 0; lane < words.size(); ++lane)
    gate.drive(port + std::to_string(lane), words[lane]);
}

std::vector<Sample> load_samples(std::istream &input, bool exchange) {
  std::string line;
  std::vector<Sample> samples;
  while (std::getline(input, line)) {
    std::istringstream fields(line);
    fields >> std::hex;
    Sample sample;
    fields >> sample.valid >> sample.tag_or_direction;
    for (uint32_t &word : sample.left) fields >> word;
    if (exchange) {
      for (uint32_t &word : sample.expected) fields >> word;
    } else {
      for (uint32_t &word : sample.right) fields >> word;
      fields >> sample.seed >> sample.expected[0];
    }
    if (!fields || sample.valid > 1 || sample.tag_or_direction > (exchange ? 1u : 7u))
      throw std::runtime_error("invalid sample on line " + std::to_string(samples.size() + 1));
    std::string extra;
    if (fields >> extra) throw std::runtime_error("extra sample fields");
    samples.push_back(sample);
  }
  if (!input.eof() || samples.empty()) throw std::runtime_error("cannot read input samples");
  return samples;
}

void require_word(uint32_t actual, uint32_t expected, unsigned edge, const std::string &port) {
  if (actual == expected) return;
  std::ostringstream message;
  message << "port " << port << " differs at edge " << edge << " (actual 0x"
          << std::hex << actual << ", expected 0x" << expected << ")";
  throw std::runtime_error(message.str());
}

int check_trace(const char *model, const char *trace, const char *stats, uint8_t initialization) {
  std::ifstream circuit_file(model), trace_file(trace);
  Circuit gate(circuit_file, initialization);
  const bool exchange = gate.has_port("ready");
  const auto samples = load_samples(trace_file, exchange);
  std::deque<size_t> accepted;
  std::array<size_t, 2> directions{};
  unsigned groups = 0, min_edges = std::numeric_limits<unsigned>::max(), max_edges = 0;
  const unsigned cycles = samples.size();
  const Sample zero;
  for (int edge = -6; edge < int(cycles); ++edge) {
    const bool recording = edge >= 0;
    const Sample &sample = !recording ? zero : samples[edge];
    gate.drive("clk", 0);
    gate.drive("rst_n", recording);
    gate.drive("valid", sample.valid);
    if (exchange) {
      gate.drive("to_posit", sample.tag_or_direction);
      drive_words(gate, "words", sample.left);
    } else {
      gate.drive("row", sample.tag_or_direction);
      drive_words(gate, "a", sample.left);
      drive_words(gate, "b", sample.right);
      gate.drive("seed", sample.seed);
    }
    gate.settle();
    gate.sample(recording);
    if (recording) {
      const bool output_valid = gate.read("result_valid");
      if (!exchange) {
        const bool due = !accepted.empty() && accepted.front() + 4 == size_t(edge);
        require_word(output_valid, due, edge, "result_valid");
      }
      if (output_valid) {
        if (accepted.empty()) throw std::runtime_error("unexpected retirement");
        const size_t issued = accepted.front();
        accepted.pop_front();
        const auto &request = samples[issued];
        if (exchange) {
          require_word(sample.tag_or_direction, request.tag_or_direction, edge, "direction");
          ++directions.at(request.tag_or_direction);
          for (size_t lane = 0; lane < request.expected.size(); ++lane) {
            const auto port = "result" + std::to_string(lane);
            require_word(gate.read(port), request.expected[lane], edge, port);
          }
        } else {
          require_word(gate.read("result_row"), request.tag_or_direction, edge, "result_row");
          require_word(gate.read("result"), request.expected[0], edge, "result");
        }
        const unsigned edges = edge - issued;
        min_edges = std::min(min_edges, edges);
        max_edges = std::max(max_edges, edges);
        ++groups;
      }
      if (sample.valid) {
        if (exchange && !gate.read("ready")) throw std::runtime_error("exchange backpressure");
        accepted.push_back(edge);
      }
    }
    gate.drive("clk", 1);
    gate.settle();
    gate.sample(recording);
  }
  if (!accepted.empty()) throw std::runtime_error("pending transactions after the flush");
  const uint64_t duration = uint64_t(cycles) * 2 * half_period_ps;
  std::ofstream output(stats);
  output << duration << '\n';
  gate.save_activity(output);
  if (!output) throw std::runtime_error("could not write gate activity");
  std::cout << "{\"cycles\":" << cycles << ",\"input_cycles\":" << samples.size()
            << ",\"groups\":" << groups << ",\"word_results_checked\":" << groups * (exchange ? 4 : 1)
            << ",\"fused_steps\":" << (exchange ? 0 : 4 * groups)
            << ",\"to_posit_groups\":" << directions[1] << ",\"to_ieee_groups\":" << directions[0]
            << ",\"min_latency_edges\":" << (groups ? min_edges : 0)
            << ",\"max_latency_edges\":" << max_edges << ",\"mismatches\":0,\"duration_ps\":"
            << duration << "}\n";
  return 0;
}
}  // namespace

int main(int argc, char **argv) {
  if (argc != 5) return 2;
  try {
    const std::string initialization = argv[4];
    if (initialization == "zero") return check_trace(argv[1], argv[2], argv[3], 0);
    if (initialization == "one") return check_trace(argv[1], argv[2], argv[3], 1);
    if (initialization == "unknown") return check_trace(argv[1], argv[2], argv[3], unknown);
    return 2;
  } catch (const std::exception &failure) {
    std::cerr << failure.what() << '\n';
    return 1;
  }
}
