// Use the exact RTL memory driver with a zero-delay Nangate45 gate evaluator.
#define main prior_simulator_main
#include "liberty_simulator.inc"
#undef main

#include <array>
#include <cstdlib>

class Vcompare_top {
public:
    uint32_t matrix_addr = 0, vector_addr = 0, output_addr = 0, m = 0, k = 0, format = 0;
    uint32_t mem_addr = 0, event_phase = 0;
    bool clk = false, rst_n = false, start = false, select_posit = false, streaming = false;
    bool done = false, fault = false, mem_req = false, mem_we = false, mem_gnt = false, mem_valid = false;
    bool event_mac = false, event_exchange = false;
    std::array<uint32_t, 4> mem_read{}, mem_write{};

    // The unchanged driver can emit RTL-only internal traces in its RTL build.
    std::array<uint32_t, 4> trace_a{}, trace_b{}, trace_exchange{};
    uint32_t trace_seed = 0, trace_row = 0;
    bool trace_exchange_to_posit = false;

    Vcompare_top() : input_(environment("PACKED_GATE_CIRCUIT")), gate_(input_, 0) {}

    ~Vcompare_top() {
        std::ofstream stats(environment("PACKED_GATE_ACTIVITY"));
        stats << measured_ * 2 * half_period_ps << '\n';
        gate_.save_activity(stats);
    }

    void eval() {
        gate_.drive("rst_n", rst_n);
        gate_.drive("start", start);
        gate_.drive("matrix_addr", matrix_addr);
        gate_.drive("vector_addr", vector_addr);
        gate_.drive("output_addr", output_addr);
        gate_.drive("m", m);
        gate_.drive("k", k);
        gate_.drive("format", format);
        gate_.drive("streaming", streaming);
        gate_.drive("mem_gnt", mem_gnt);
        gate_.drive("mem_valid", mem_valid);
        for (size_t lane = 0; lane < 4; ++lane)
            gate_.drive("mem_read" + std::to_string(lane), mem_read[lane]);
        const bool rising = clk && !previous_clock_;
        const bool measure = rising && armed_ && rst_n && !done;
        if (rising) {
            // Inputs already hold the final grant and read response for this cycle.
            gate_.settle();
            gate_.sample(measure);
        }
        gate_.drive("clk", clk);
        gate_.settle();
        if (rising) gate_.sample(measure);
        if (rising && start && rst_n) armed_ = true;
        measured_ += measure;
        previous_clock_ = clk;
        done = gate_.read("done");
        fault = gate_.read("fault");
        mem_req = gate_.read("mem_req");
        mem_we = gate_.read("mem_we");
        mem_addr = gate_.read("mem_addr");
        event_phase = gate_.read("event_phase");
        event_mac = gate_.read("event_mac");
        event_exchange = gate_.read("event_exchange");
        if (mem_req && mem_we) {
            for (size_t lane = 0; lane < 4; ++lane)
                mem_write[lane] = gate_.read("mem_write" + std::to_string(lane));
        }
    }

private:
    static const char* environment(const char* name) {
        const char* value = std::getenv(name);
        if (!value) throw std::runtime_error(std::string("missing ") + name);
        return value;
    }

    std::ifstream input_;
    Circuit gate_;
    bool previous_clock_ = false, armed_ = false;
    uint64_t measured_ = 0;
};
