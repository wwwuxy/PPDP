module packed_gemv_mmio #(
    parameter bit PrefetchTiles = 0
) (
    input  logic         clk_i, rst_ni, start_i,
    input  logic [63:0]  matrix_i, vector_i, output_i, command_i,
    output logic [63:0]  status_o, traffic_o, cycles_o, events_o,
    output logic         mem_req_o, mem_we_o,
    output logic [63:0]  mem_addr_o,
    output logic [127:0] mem_wdata_o,
    input  logic         mem_gnt_i, mem_valid_i,
    input  logic [127:0] mem_rdata_i
);
  typedef enum logic [1:0] {Idle, Running, Done, Fault} state_t;
  state_t state_q;
  logic launch_q, done, fault;
  logic [31:0] address, matrix_q, vector_q, output_q;
  logic [15:0] m_q, k_q;
  logic [1:0] format_q;
  logic posit_q, stream_q, event_mac, event_exchange;
  logic [2:0] event_phase;
  logic [19:0] vector_reads_q, weight_reads_q, output_writes_q;
  logic [31:0] mac_events_q, exchange_events_q;

  assign status_o = 64'h50474d00 + 64'(state_q);
  assign traffic_o = {4'b0, output_writes_q, weight_reads_q, vector_reads_q};
  assign events_o = {exchange_events_q, mac_events_q};
  assign mem_addr_o = {32'b0, address};

  compare_top #(.PrefetchTiles(PrefetchTiles)) endpoints (
      .clk(clk_i), .rst_n(rst_ni), .start(launch_q), .select_posit(posit_q),
      .matrix_addr(matrix_q), .vector_addr(vector_q), .output_addr(output_q),
      .m(m_q), .k(k_q), .format(format_q), .streaming(stream_q),
      .done(done), .fault(fault), .mem_req(mem_req_o), .mem_we(mem_we_o),
      .mem_addr(address), .mem_write(mem_wdata_o), .mem_gnt(mem_gnt_i),
      .mem_valid(mem_valid_i), .mem_read(mem_rdata_i),
      .event_mac(event_mac), .event_exchange(event_exchange), .event_phase(event_phase)
  );

  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      state_q <= Idle;
      launch_q <= 1'b0;
      matrix_q <= '0;
      vector_q <= '0;
      output_q <= '0;
      m_q <= '0;
      k_q <= '0;
      format_q <= '0;
      posit_q <= 1'b0;
      stream_q <= 1'b0;
      vector_reads_q <= '0;
      weight_reads_q <= '0;
      output_writes_q <= '0;
      cycles_o <= '0;
      mac_events_q <= '0;
      exchange_events_q <= '0;
    end else begin
      launch_q <= 1'b0;
      if (state_q != Running && start_i) begin
        state_q <= Running;
        launch_q <= 1'b1;
        matrix_q <= matrix_i[31:0];
        vector_q <= vector_i[31:0];
        output_q <= output_i[31:0];
        m_q <= command_i[15:0];
        k_q <= command_i[47:32];
        format_q <= command_i[17:16];
        posit_q <= command_i[18];
        stream_q <= command_i[19];
        vector_reads_q <= '0;
        weight_reads_q <= '0;
        output_writes_q <= '0;
        cycles_o <= '0;
        mac_events_q <= '0;
        exchange_events_q <= '0;
      end else if (state_q == Running && !launch_q) begin
        if (done || fault) state_q <= fault ? Fault : Done;
        else cycles_o <= cycles_o + 1'b1;
        if (event_mac) mac_events_q <= mac_events_q + 1'b1;
        if (event_exchange) exchange_events_q <= exchange_events_q + 1'b1;
        if (mem_gnt_i) begin
          if (mem_we_o) output_writes_q <= output_writes_q + 1'b1;
          else if (event_phase == 3'd1) vector_reads_q <= vector_reads_q + 1'b1;
          else weight_reads_q <= weight_reads_q + 1'b1;
        end
      end
    end
  end
endmodule
