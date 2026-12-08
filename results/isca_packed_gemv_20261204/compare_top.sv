// Simulation multiplexer. Map packed_gemv instances separately for PPA.
module compare_top #(
    parameter bit PrefetchTiles = 0,
    parameter bit InterleaveChains = 1,
    parameter int Batch = 1
) (
    input logic clk, rst_n, start, select_posit,
    input logic [31:0] matrix_addr, vector_addr, output_addr,
    input logic [15:0] m, k,
    input logic [1:0] format,
    input logic streaming,
    output logic done, fault,
    output logic mem_req, mem_we,
    output logic [31:0] mem_addr,
    output logic [127:0] mem_write,
    input logic mem_gnt, mem_valid,
    input logic [127:0] mem_read,
    output logic event_mac, event_exchange,
    output logic [2:0] event_phase,
    output logic [127:0] trace_a, trace_b, trace_exchange,
    output logic [31:0] trace_seed,
    output logic [2:0] trace_row,
    output logic trace_exchange_to_posit
);
  logic [1:0] done_i, fault_i, req_i, we_i, mac_i, exchange_i;
  logic [31:0] addr_i [2];
  logic [127:0] write_i [2];
  logic [2:0] phase_i [2];
  logic [127:0] a_i [2], b_i [2], cvt_i [2];
  logic [31:0] seed_i [2];
  logic [2:0] row_i [2];
  for (genvar i = 0; i < 2; ++i) begin : gen_endpoint
    wire active = select_posit == 1'(i);
    packed_gemv #(.Posit(i == 1), .PrefetchTiles(PrefetchTiles),
                  .InterleaveChains(InterleaveChains), .Batch(Batch)) engine (
        .clk(clk), .rst_n(rst_n), .start(start && active),
        .matrix_addr(matrix_addr), .vector_addr(vector_addr), .output_addr(output_addr),
        .m(m), .k(k), .format(format), .streaming(streaming),
        .done(done_i[i]), .fault(fault_i[i]), .mem_req(req_i[i]), .mem_we(we_i[i]),
        .mem_addr(addr_i[i]), .mem_write(write_i[i]),
        .mem_gnt(mem_gnt && active), .mem_valid(mem_valid && active),
        .mem_read(mem_read), .event_mac(mac_i[i]), .event_exchange(exchange_i[i]),
        .event_phase(phase_i[i])
    );
    assign a_i[i] = engine.mac.a;
    assign b_i[i] = engine.mac.b;
    assign seed_i[i] = engine.mac.seed;
    assign row_i[i] = 3'(engine.mac.row);
    assign cvt_i[i] = engine.exchange_in;
  end
  assign done = done_i[select_posit];
  assign fault = fault_i[select_posit];
  assign mem_req = req_i[select_posit];
  assign mem_we = we_i[select_posit];
  assign mem_addr = addr_i[select_posit];
  assign mem_write = write_i[select_posit];
  assign event_mac = mac_i[select_posit];
  assign event_exchange = exchange_i[select_posit];
  assign event_phase = phase_i[select_posit];
  assign trace_a = a_i[select_posit];
  assign trace_b = b_i[select_posit];
  assign trace_seed = seed_i[select_posit];
  assign trace_row = row_i[select_posit];
  assign trace_exchange = cvt_i[select_posit];
  assign trace_exchange_to_posit = event_phase == 1;
endmodule
