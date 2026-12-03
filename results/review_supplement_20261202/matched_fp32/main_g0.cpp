#include "VPvuTop.h"
#include "verilated.h"

#include <array>
#include <cstdint>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

struct Row {
  uint32_t id, op, seed, active;
  std::array<uint32_t, 4> a, b, golden;
  uint64_t accept = 0;
  bool accepted = false, retired = false;
};

uint32_t word(const unsigned char* p) {
  return uint32_t(p[0]) | uint32_t(p[1]) << 8 | uint32_t(p[2]) << 16 | uint32_t(p[3]) << 24;
}

std::vector<Row> load(const std::string& path) {
  std::ifstream input(path, std::ios::binary);
  if (!input) throw std::runtime_error("cannot open vector file");
  std::vector<Row> rows;
  std::array<unsigned char, 64> bytes;
  while (input.read(reinterpret_cast<char*>(bytes.data()), bytes.size())) {
    Row row{};
    row.id = word(bytes.data()); row.op = word(bytes.data() + 4);
    row.seed = word(bytes.data() + 8); row.active = word(bytes.data() + 12);
    if (row.id != rows.size() + 1 || (row.op != 1 && row.op != 3) || row.active != 4)
      throw std::runtime_error("bad ID, operation or active prefix");
    for (size_t lane = 0; lane < 4; ++lane) {
      row.a[lane] = word(bytes.data() + 16 + lane * 4);
      row.b[lane] = word(bytes.data() + 32 + lane * 4);
      row.golden[lane] = word(bytes.data() + 48 + lane * 4);
      for (uint32_t bits : {row.a[lane], row.b[lane], row.golden[lane]})
        if ((bits & 0x7f800000u) == 0 || (bits & 0x7f800000u) == 0x7f800000u)
          throw std::runtime_error("G0 record is outside finite normal domain");
    }
    rows.push_back(row);
  }
  if (input.gcount() || rows.empty()) throw std::runtime_error("empty or partial input record");
  return rows;
}

void drive(VPvuTop& d, const Row& r) {
  d.io_float_i_0 = r.a[0]; d.io_float_i_1 = r.a[1];
  d.io_float_i_2 = r.a[2]; d.io_float_i_3 = r.a[3];
  d.io_float_i2_0 = r.b[0]; d.io_float_i2_1 = r.b[1];
  d.io_float_i2_2 = r.b[2]; d.io_float_i2_3 = r.b[3];
  d.io_in_tag = r.id; d.io_op = r.op;
}

struct Response {
  uint32_t tag, op;
  std::array<uint64_t, 4> bits;
  bool operator==(const Response& r) const { return tag == r.tag && op == r.op && bits == r.bits; }
};

Response sample(const VPvuTop& d) {
  return {d.io_out_tag, d.io_out_op,
          {d.io_float_o_0, d.io_float_o_1, d.io_float_o_2, d.io_float_o_3}};
}

void tick(VPvuTop& d) {
  d.clock = 1; d.eval(); d.clock = 0; d.eval();
}

int main(int argc, char** argv) {
  try {
    if (argc != 4) throw std::runtime_error("usage: VPvuTop inputs.bin output-prefix sat|gap|stall|random");
    const std::string mode = argv[3];
    if (mode != "sat" && mode != "gap" && mode != "stall" && mode != "random")
      throw std::runtime_error("unknown supply mode");
    auto rows = load(argv[1]);
    std::ofstream events(std::string(argv[2]) + "-events.csv");
    std::ofstream errors(std::string(argv[2]) + "-mismatches.csv");
    std::ofstream summary(std::string(argv[2]) + "-summary.json");
    if (!events || !errors || !summary) throw std::runtime_error("cannot open output files");
    const std::string header = "row_id,opcode,seed,accept_edge,retire_edge,lane,a,b,expected,actual,match\n";
    events << header; errors << header;
    VerilatedContext context;
    VPvuTop d(&context);
    d.clock = 0; d.reset = 1; d.io_in_valid = 0; d.io_out_ready = 0;
    d.io_Isposit = 0; d.io_Outposit = 0; d.io_float_mode = 3;
    d.io_float_posit = 0; d.io_src_posit_width = 32; d.io_dst_posit_width = 32; d.io_vector_size = 4;
    d.io_posit_i1_0 = 0; d.io_posit_i1_1 = 0; d.io_posit_i1_2 = 0; d.io_posit_i1_3 = 0;
    d.io_posit_i2_0 = 0; d.io_posit_i2_1 = 0; d.io_posit_i2_2 = 0; d.io_posit_i2_3 = 0;
    d.io_posit_i3 = 0; drive(d, rows[0]); d.eval(); tick(d); tick(d);
    d.reset = 0; d.eval();
    uint64_t accepted = 0, retired = 0, mismatches = 0, protocol = 0, edge = 0;
    uint64_t first_accept = 0, last_retire = 0, input_stall = 0, sink_stall = 0;
    std::array<uint64_t, 4> op_mismatches{}, op_rows{}, op_bad_rows{};
    bool pending = false, held = false;
    Response held_response{};
    uint32_t calendar = 0x6d617463u;
    unsigned drain = 0;
    // Calendar advances every edge, including DUT stalls; a held source stays valid.
    for (edge = 1; edge < 1000000 && drain < 12; ++edge) {
      calendar ^= calendar << 13; calendar ^= calendar >> 17; calendar ^= calendar << 5;
      bool source = mode != "gap" || (edge - 1) % 4 != 3;
      bool sink = mode != "stall" || (edge - 1) % 5 < 3;
      if (mode == "random") { source = (calendar & 3) != 0; sink = ((calendar >> 2) & 7) > 1; }
      if (!pending && accepted < rows.size() && source) pending = true;
      if (pending) drive(d, rows[accepted]);
      d.io_in_valid = pending; d.io_out_ready = sink; d.eval();
      const Response response = sample(d);
      if (held && (!d.io_out_valid || !(response == held_response))) {
        ++protocol; std::cerr << "unstable blocked response edge=" << edge << '\n';
      }
      held = d.io_out_valid && !sink; held_response = response;
      if (d.io_in_valid && !d.io_in_ready) ++input_stall;
      if (held) ++sink_stall;
      if (d.io_in_valid && d.io_in_ready) {
        Row& row = rows[accepted]; row.accept = edge; row.accepted = true;
        if (!accepted) first_accept = edge;
        ++accepted; pending = false;
      }
      if (d.io_out_valid && sink) {
        if (!response.tag || response.tag > rows.size()) {
          ++protocol; std::cerr << "unknown response tag=" << response.tag << '\n';
        } else {
          Row& row = rows[response.tag - 1];
          if (!row.accepted || row.retired || row.op != response.op) {
            ++protocol; std::cerr << "invalid or duplicate response tag=" << response.tag << '\n';
          } else {
            bool bad_row = false;
            for (size_t lane = 0; lane < row.active; ++lane) {
              const bool match = response.bits[lane] == row.golden[lane];
              auto write = [&](std::ostream& s) {
                s << std::dec << row.id << ',' << row.op << ',' << row.seed << ',' << row.accept
                  << ',' << edge << ',' << lane << ',' << std::hex << std::setfill('0')
                  << std::setw(8) << row.a[lane] << ',' << std::setw(8) << row.b[lane] << ','
                  << std::setw(8) << row.golden[lane] << ',' << std::setw(16) << response.bits[lane]
                  << ',' << std::dec << match << '\n';
              };
              write(events);
              if (!match) {
                ++mismatches; ++op_mismatches[row.op]; bad_row = true; write(errors);
                if (mismatches <= 8) { std::cout << "MISMATCH "; write(std::cout); }
              }
            }
            ++op_rows[row.op]; op_bad_rows[row.op] += bad_row;
            row.retired = true; ++retired; last_retire = edge;
          }
        }
      }
      tick(d);
      if (retired == rows.size()) ++drain;
    }
    if (accepted != rows.size() || retired != rows.size()) {
      ++protocol; std::cerr << "timeout/incomplete accepted=" << accepted << " retired=" << retired << '\n';
    }
    d.final();
    const int exit = (mismatches || protocol) ? 1 : 0;
    auto report = [&](std::ostream& s) {
      s << "{\"boundary\":\"DFPVU native PvuTop\",\"gate\":\"G0\",\"mode\":\"" << mode
        << "\",\"requests\":" << rows.size() << ",\"accepted\":" << accepted << ",\"retired\":" << retired
        << ",\"scalar_results\":" << retired * 4 << ",\"mismatches\":" << mismatches
        << ",\"protocol_errors\":" << protocol << ",\"first_accept_edge\":" << first_accept
        << ",\"last_retire_edge\":" << last_retire << ",\"diagnostic_cycles\":" << last_retire - first_accept + 1
        << ",\"input_stall_cycles\":" << input_stall << ",\"sink_stall_cycles\":" << sink_stall
        << ",\"add_requests\":" << op_rows[1] << ",\"add_bad_requests\":" << op_bad_rows[1]
        << ",\"add_scalar_mismatches\":" << op_mismatches[1] << ",\"mul_requests\":" << op_rows[3]
        << ",\"mul_bad_requests\":" << op_bad_rows[3] << ",\"mul_scalar_mismatches\":" << op_mismatches[3]
        << ",\"exit_code\":" << exit << "}\n";
    };
    report(summary); report(std::cout);
    return exit;
  } catch (const std::exception& error) {
    std::cerr << error.what() << '\n'; return 2;
  }
}
