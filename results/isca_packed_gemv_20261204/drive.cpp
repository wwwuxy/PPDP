#include "Vcompare_top.h"
#include <array>
#include <cstdint>
#include <cstdlib>
#include <deque>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
#ifndef PACKED_BATCH
#define PACKED_BATCH 1
#endif
constexpr unsigned Batch = PACKED_BATCH;
using Beat = std::array<uint32_t, 4>;
using Header = std::array<uint32_t, 5>;

void read_exact(std::ifstream& stream, void* address, size_t bytes) {
    if (!stream.read(static_cast<char*>(address), bytes)) {
        throw std::runtime_error("incomplete workload");
    }
}

struct Fixture {
    unsigned rows, depth, format, posit;
    std::vector<Beat> weights, activations;
    std::vector<uint32_t> expected;

    explicit Fixture(const char* path) {
        std::ifstream file(path, std::ios::binary);
        Header header{};
        read_exact(file, header.data(), sizeof(header));
        if (header[0] != 0x564d4550) throw std::runtime_error("incorrect fixture magic");
        rows = header[1];
        depth = header[2];
        format = header[3];
        posit = header[4];
        if (!rows || rows % 8 || !depth || depth % 4 || depth > 8192 || format > 3 || posit > 1) {
            throw std::runtime_error("invalid shape or format");
        }
        weights.resize(size_t(rows) * depth / (format == 0 ? 4 : 8));
        activations.resize(depth * Batch / 4);
        expected.resize(rows * Batch);
        read_exact(file, weights.data(), weights.size() * sizeof(Beat));
        read_exact(file, activations.data(), activations.size() * sizeof(Beat));
        read_exact(file, expected.data(), expected.size() * sizeof(uint32_t));
        if (file.peek() != EOF) throw std::runtime_error("trailing fixture data");
    }
};

struct Reply {
    uint64_t cycle;
    Beat data;
};

void tick(Vcompare_top& dut) {
    dut.clk = 1;
    dut.eval();
    dut.clk = 0;
    dut.eval();
}

void measure(const Fixture& fixture, unsigned interval, unsigned memory_latency, bool streaming,
             const char* trace_prefix) {
    if (interval == 0 || memory_latency == 0) throw std::runtime_error("zero memory timing");
    Vcompare_top dut;
    dut.clk = 0;
    dut.rst_n = 0;
    dut.start = 0;
    dut.mem_gnt = 0;
    dut.mem_valid = 0;
    dut.select_posit = fixture.posit;
    for (unsigned cycle = 0; cycle < 3; ++cycle) tick(dut);
    dut.rst_n = 1;
    dut.start = 1;
    dut.format = fixture.format;
    dut.streaming = streaming;
    dut.m = fixture.rows;
    dut.k = fixture.depth;
    dut.matrix_addr = 0;
    dut.vector_addr = 16 * fixture.weights.size();
    dut.output_addr = dut.vector_addr + 16 * fixture.activations.size();
    tick(dut);
    dut.start = 0;
    std::vector<Beat> output(fixture.rows * Batch / 4);
    std::vector<bool> written(output.size(), false);
    std::deque<Reply> pending;
    unsigned weight_reads = 0, vector_reads = 0, writes = 0, macs = 0, exchanges = 0, overlap = 0;
    const auto beats_per_tile = fixture.weights.size() / (fixture.rows / 8);
    unsigned early_reads = 0, early_with_mac = 0;
    std::array<unsigned, 8> phases{};
    std::ofstream mac_trace, exchange_trace;
    if (trace_prefix) {
        mac_trace.open(std::string(trace_prefix) + "-mac.txt");
        exchange_trace.open(std::string(trace_prefix) + "-exchange.txt");
        if (!mac_trace || !exchange_trace) throw std::runtime_error("could not open trace");
    }
    uint64_t cycles = 0;
    const uint64_t budget = 40 * (fixture.weights.size() + fixture.activations.size() + output.size())
                          * (interval + memory_latency + 1);
    while (!dut.done && !dut.fault && cycles < budget) {
        dut.mem_gnt = 0;
        dut.mem_valid = !pending.empty() && pending.front().cycle == cycles;
        if (dut.mem_valid) {
            for (unsigned lane = 0; lane < 4; ++lane) dut.mem_read[lane] = pending.front().data[lane];
            pending.pop_front();
        }
        dut.eval();
        dut.mem_gnt = dut.mem_req && cycles % interval == 0;
        dut.eval();
        ++phases.at(dut.event_phase);
        macs += dut.event_mac;
        exchanges += dut.event_exchange;
        if (trace_prefix) {
            mac_trace << std::hex << unsigned(dut.event_mac) << ' ' << unsigned(dut.trace_row);
            for (unsigned lane = 0; lane < 4; ++lane) mac_trace << ' ' << dut.trace_a[lane];
            for (unsigned lane = 0; lane < 4; ++lane) mac_trace << ' ' << dut.trace_b[lane];
            mac_trace << ' ' << dut.trace_seed << '\n';
            exchange_trace << std::hex << unsigned(dut.event_exchange) << ' '
                           << unsigned(dut.trace_exchange_to_posit);
            for (unsigned lane = 0; lane < 4; ++lane) exchange_trace << ' ' << dut.trace_exchange[lane];
            exchange_trace << '\n';
        }
        if (dut.mem_gnt) {
            const auto addr = dut.mem_addr;
            if (addr % 16) throw std::runtime_error("unaligned beat");
            if (dut.mem_we) {
                if (addr < dut.output_addr) throw std::runtime_error("store to operand range");
                const auto index = (addr - dut.output_addr) / 16;
                if (written.at(index)) throw std::runtime_error("duplicate store");
                written[index] = true;
                for (unsigned lane = 0; lane < 4; ++lane) output[index][lane] = dut.mem_write[lane];
                ++writes;
            } else if (addr < dut.vector_addr) {
                if (addr / 16 / beats_per_tile > writes / (2 * Batch)) {
                    ++early_reads;
                    early_with_mac += dut.event_mac;
                }
                pending.push_back({cycles + memory_latency, fixture.weights.at(addr / 16)});
                ++weight_reads;
                overlap += dut.event_mac;
            } else if (addr < dut.output_addr) {
                pending.push_back({cycles + memory_latency,
                                   fixture.activations.at((addr - dut.vector_addr) / 16)});
                ++vector_reads;
            } else {
                throw std::runtime_error("load past operands");
            }
        }
        tick(dut);
        ++cycles;
    }
    if (!dut.done || dut.fault || !pending.empty()) throw std::runtime_error("engine did not finish cleanly");
    if (std::getenv("REQUIRE_NEXT_TILE_READ") && early_reads == 0)
        throw std::runtime_error("no next-tile read before the previous tile's final store");
    if (weight_reads != fixture.weights.size() || vector_reads != fixture.activations.size()
        || writes != output.size() || macs != fixture.rows * fixture.depth * Batch / 4
        || exchanges != (fixture.posit ? (fixture.depth + fixture.rows) * Batch / 4 : 0)) {
        throw std::runtime_error("unexpected memory or arithmetic events");
    }
    unsigned mismatches = 0;
    for (unsigned index = 0; index < fixture.expected.size(); ++index) {
        if (output[index / 4][index % 4] != fixture.expected[index]) {
            if (mismatches == 0)
                std::cerr << "first mismatch row=" << index << " observed=0x" << std::hex
                          << output[index / 4][index % 4] << " expected=0x" << fixture.expected[index]
                          << std::dec << '\n';
            ++mismatches;
        }
    }
    std::cout << "{\"cycles\":" << cycles << ",\"interval\":" << interval
              << ",\"memory_latency\":" << memory_latency << ",\"streaming\":" << streaming
              << ",\"weight_reads\":" << weight_reads << ",\"vector_reads\":" << vector_reads
              << ",\"writes\":" << writes << ",\"mac_groups\":" << macs
              << ",\"exchange_groups\":" << exchanges << ",\"overlap_cycles\":" << overlap
              << ",\"next_tile_reads\":" << early_reads << ",\"next_tile_reads_with_mac\":" << early_with_mac
              << ",\"vector_cycles\":" << phases[1] << ",\"weight_cycles\":" << phases[2]
              << ",\"write_cycles\":" << phases[3] << ",\"mismatches\":" << mismatches << "}\n";
    if (mismatches) throw std::runtime_error("output words differ from the reference");
}
}  // namespace

int main(int argc, char** argv) {
    try {
        if (argc != 5 && argc != 6)
            throw std::runtime_error("usage: CompareTop fixture interval latency streaming [trace-prefix]");
        Fixture fixture(argv[1]);
        measure(fixture, std::stoul(argv[2]), std::stoul(argv[3]), std::stoul(argv[4]) != 0,
                argc == 6 ? argv[5] : nullptr);
        return 0;
    } catch (const std::exception& failure) {
        std::cerr << failure.what() << '\n';
        return 1;
    }
}
