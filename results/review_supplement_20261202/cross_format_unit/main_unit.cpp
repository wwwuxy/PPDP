#ifdef CROSS_FPNEW
#include "VFPnew32x4.h"
using Dut = VFPnew32x4;
#else
#include "VPvuTop.h"
using Dut = VPvuTop;
#endif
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
  std::array<unsigned char, 112> bytes;
  while (input.read(reinterpret_cast<char*>(bytes.data()), bytes.size())) {
    Row row{};
    row.id = word(bytes.data()); row.op = word(bytes.data() + 4);
    row.seed = word(bytes.data() + 8); row.active = word(bytes.data() + 12);
    if (row.id != rows.size() + 1 || (row.op != 1 && row.op != 3) || (row.active < 1 || row.active > 4))
      throw std::runtime_error("bad ID, operation or active prefix");
    for (size_t lane = 0; lane < 4; ++lane) {
#ifdef CROSS_FPNEW
      constexpr size_t offset = 16, golden_offset = 80;
#else
      constexpr size_t offset = 48, golden_offset = 96;
#endif
      row.a[lane] = word(bytes.data() + offset + lane * 4);
      row.b[lane] = word(bytes.data() + offset + 16 + lane * 4);
      row.golden[lane] = word(bytes.data() + golden_offset + lane * 4);
      if (lane >= row.active && (row.a[lane] || row.b[lane] || row.golden[lane]))
        throw std::runtime_error("inactive binary lane is not zero");
    }
    rows.push_back(row);
  }
  if (input.gcount() || rows.empty()) throw std::runtime_error("empty or partial input record");
  return rows;
}

void drive(Dut& d, const Row& r) {
  d.io_posit_i1_0=r.a[0]; d.io_posit_i1_1=r.a[1]; d.io_posit_i1_2=r.a[2]; d.io_posit_i1_3=r.a[3];
  d.io_posit_i2_0=r.b[0]; d.io_posit_i2_1=r.b[1]; d.io_posit_i2_2=r.b[2]; d.io_posit_i2_3=r.b[3];
  d.io_vector_size=r.active; d.io_in_tag=r.id; d.io_op=r.op;
}

struct Response {
  uint32_t tag, op;
  std::array<uint64_t, 4> bits;
  std::array<uint32_t,4> flags{};
  bool operator==(const Response& r) const { return tag == r.tag && op == r.op && bits == r.bits && flags == r.flags; }
};

Response sample(const Dut& d) {
  Response r{d.io_out_tag,d.io_out_op,{d.io_posit_o_0,d.io_posit_o_1,d.io_posit_o_2,d.io_posit_o_3}};
#ifdef CROSS_FPNEW
  r.flags={d.flags_0,d.flags_1,d.flags_2,d.flags_3};
#endif
  return r;
}

void tick(Dut& d) {
  d.clock = 1; d.eval(); d.clock = 0; d.eval();
}

int main(int argc, char** argv) {
  try {
    if (argc != 4) throw std::runtime_error("usage: unit inputs.bin output-prefix sat|gap|stall|random");
    const std::string mode = argv[3];
    if (mode != "sat" && mode != "gap" && mode != "stall" && mode != "random")
      throw std::runtime_error("unknown supply mode");
    auto rows = load(argv[1]);
    std::ofstream events(std::string(argv[2]) + "-events.csv");
    std::ofstream errors(std::string(argv[2]) + "-mismatches.csv");
    std::ofstream summary(std::string(argv[2]) + "-summary.json");
    if (!events || !errors || !summary) throw std::runtime_error("cannot open output files");
    const std::string header = "row_id,opcode,seed,accept_edge,retire_edge,lane,a,b,expected,actual,match,flags\n";
    events << header; errors << header;
    VerilatedContext context;
    Dut d(&context);
    d.clock = 0; d.reset = 1; d.io_in_valid = 0; d.io_out_ready = 0;
#ifndef CROSS_FPNEW
    d.io_Isposit = 1; d.io_Outposit = 1; d.io_float_mode = 3;
    d.io_float_posit = 0; d.io_src_posit_width = 32; d.io_dst_posit_width = 32; d.io_vector_size = 4;
    d.io_posit_i1_0 = 0; d.io_posit_i1_1 = 0; d.io_posit_i1_2 = 0; d.io_posit_i1_3 = 0;
    d.io_posit_i2_0 = 0; d.io_posit_i2_1 = 0; d.io_posit_i2_2 = 0; d.io_posit_i2_3 = 0;
    d.io_posit_i3 = 0;
#endif
    drive(d, rows[0]); d.eval(); tick(d); tick(d);
    d.reset = 0; d.eval();
    uint64_t accepted = 0, retired = 0, mismatches = 0, protocol = 0, edge = 0;
    uint64_t first_accept = 0, last_retire = 0, input_stall = 0, sink_stall = 0;
    std::array<uint64_t, 4> op_mismatches{}, op_rows{}, op_bad_rows{};
    bool pending = false, held = false;
    Response held_response{};
    uint32_t calendar = 0x6d617463u;
    unsigned drain = 0;
    uint64_t work=0, latency_first=0, source_gaps=0, output_idle=0;
    for(const auto& r:rows) work+=r.active;
#ifdef CROSS_FPNEW
    std::vector<std::array<uint64_t,4>> lane_accept(rows.size()),lane_complete(rows.size());
    std::ofstream lane_events(std::string(argv[2])+"-lanes.csv");
    lane_events<<"edge,event,lane,tag\n";
#endif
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
#ifdef CROSS_FPNEW
      std::array<uint32_t,4> out_tags{d.lane_out_tag_0,d.lane_out_tag_1,d.lane_out_tag_2,d.lane_out_tag_3};
      for(size_t lane=0;lane<4;++lane) {
        for(unsigned kind=0;kind<2;++kind) {
          if(!((kind?d.lane_out_fire:d.lane_in_fire)&(1u<<lane))) continue;
          const uint32_t tag=kind?out_tags[lane]:d.lane_in_tag;
          lane_events<<edge<<','<<(kind?"complete":"accept")<<','<<lane<<','<<tag<<'\n';
          if(!tag || tag>rows.size() || !rows[tag-1].accepted || lane>=rows[tag-1].active) ++protocol;
          else {
            auto& item=kind?lane_complete[tag-1][lane]:lane_accept[tag-1][lane];
            if(item || (kind && !lane_accept[tag-1][lane])) ++protocol;
            item=edge;
          }
        }
      }
#endif
      if(retired<rows.size() && (first_accept || (d.io_in_valid && d.io_in_ready))) {
        source_gaps+=!d.io_in_valid && accepted<rows.size();
        output_idle+=!d.io_out_valid;
      }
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
            for (size_t lane = 0; lane < 4; ++lane) {
              const bool match = response.bits[lane] == row.golden[lane];
              if(lane>=row.active && (!match || response.flags[lane])) ++protocol;
              auto write = [&](std::ostream& s) {
                s << std::dec << row.id << ',' << row.op << ',' << row.seed << ',' << row.accept
                  << ',' << edge << ',' << lane << ',' << std::hex << std::setfill('0')
                  << std::setw(8) << row.a[lane] << ',' << std::setw(8) << row.b[lane] << ','
                  << std::setw(8) << row.golden[lane] << ',' << std::setw(16) << response.bits[lane]
                  << ',' << std::dec << match << ',' << response.flags[lane] << '\n';
              };
              write(events);
              if (!match) {
                ++mismatches; ++op_mismatches[row.op]; bad_row = true; write(errors);
                if (mismatches <= 8) { std::cout << "MISMATCH "; write(std::cout); }
              }
            }
            ++op_rows[row.op]; op_bad_rows[row.op] += bad_row;
            if(!retired) latency_first=edge-first_accept;
            if(row.id!=retired+1) ++protocol;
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
#ifdef CROSS_FPNEW
    if(d.adapter_error) ++protocol;
    for(size_t i=0;i<rows.size();++i) for(size_t l=0;l<rows[i].active;++l)
      if(!lane_accept[i][l] || !lane_complete[i][l]) ++protocol;
#endif
    d.final();
    const int exit = (mismatches || protocol) ? 1 : 0;
    auto report = [&](std::ostream& s) {
      s << "{\"boundary\":\"cross-format unit\",\"mode\":\"" << mode
        << "\",\"requests\":" << rows.size() << ",\"accepted\":" << accepted << ",\"retired\":" << retired
        << ",\"scalar_results\":" << work << ",\"mismatches\":" << mismatches
        << ",\"protocol_errors\":" << protocol << ",\"first_accept_edge\":" << first_accept
        << ",\"last_retire_edge\":" << last_retire << ",\"diagnostic_cycles\":" << last_retire - first_accept + 1
        << ",\"input_stall_cycles\":" << input_stall << ",\"sink_stall_cycles\":" << sink_stall
        << ",\"add_requests\":" << op_rows[1] << ",\"add_bad_requests\":" << op_bad_rows[1]
        << ",\"add_scalar_mismatches\":" << op_mismatches[1] << ",\"mul_requests\":" << op_rows[3]
        << ",\"mul_bad_requests\":" << op_bad_rows[3] << ",\"mul_scalar_mismatches\":" << op_mismatches[3]
        << ",\"first_latency_edges\":"<<latency_first<<",\"source_gap_cycles\":"<<source_gaps<<",\"output_idle_cycles\":"<<output_idle
        << ",\"exit_code\":" << exit << "}\n";
    };
    report(summary); report(std::cout);
    return exit;
  } catch (const std::exception& error) {
    std::cerr << error.what() << '\n'; return 2;
  }
}
