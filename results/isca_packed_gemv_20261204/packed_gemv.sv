// Weight order is tile, K group, output row, term. A narrow beat holds two groups.
module packed_gemv #(
    parameter bit Posit = 1,
    parameter int MaxK = 8192,
    parameter int FifoDepth = 32,
    parameter bit PrefetchTiles = 0,
    parameter bit InterleaveChains = 1,
    parameter bit ForceCanonical = 0,
    parameter int Batch = 1
) (
    input logic clk, rst_n, start,
    input logic [31:0] matrix_addr, vector_addr, output_addr,
    input logic [15:0] m, k,
    input logic [1:0] format, // 0 canonical32, 1 Posit16, 2 binary16, 3 BF16
    input logic streaming,
    output logic done, fault,
    output logic mem_req, mem_we,
    output logic [31:0] mem_addr,
    output logic [127:0] mem_write,
    input logic mem_gnt, mem_valid,
    input logic [127:0] mem_read,
    output logic event_mac, event_exchange,
    output logic [2:0] event_phase
);
  typedef enum logic [2:0] {Idle, LoadVector, Weights, OutputRows, Done, Fault} phase_t;
  localparam int AddrBits = $clog2(FifoDepth);
  localparam int VecBits = $clog2(MaxK / 4 * Batch);
  localparam int TagBits = $clog2(8 * Batch);
  localparam int CountBits = 16 + $clog2(Batch);
  localparam int OutputBits = $clog2(2 * Batch);
  phase_t phase;
  logic [127:0] fifo [FifoDepth];
  logic [127:0] x_groups [MaxK / 4 * Batch];
  logic [31:0] accum [8 * Batch];
  logic [8 * Batch - 1:0] busy;
  logic [15:0] requests, replies, removed;
  logic [CountBits-1:0] issued, finished;
  logic [15:0] groups_per_row, row_count, row_base;
  logic [31:0] matrix_q, vector_q, output_q;
  logic [1:0] format_q;
  logic stream_q, draining, high_half, store_inflight, store_ready;
  logic [OutputBits-1:0] output_part;
  logic [127:0] store_data, head, narrowed;
  logic [63:0] narrow_source;
  logic [15:0] beats, tile_groups, vector_groups;
  logic [CountBits-1:0] tile_ops;
  logic [15:0] read_limit;
  logic [AddrBits-1:0] tile_slot;
  logic prefetch, can_read_weights, write_ready;
  logic has_data, load_group, discard_beat, can_issue_read;
  logic mac_valid, mac_out_valid, cvt_valid, cvt_ready, cvt_out_valid;
  logic [TagBits-1:0] active_row, retired_row;
  logic [VecBits-1:0] activation_index;
  logic last_batch_copy;
  logic [127:0] exchange_in, exchange_out, output_words;
  logic [31:0] mac_result;

  function automatic logic [31:0] widen_half(input logic [15:0] half_word);
    logic [4:0] exp;
    logic [9:0] fraction;
    logic [7:0] big_exp;
    logic [23:0] significand;
    int leading;
    exp = half_word[14:10];
    fraction = half_word[9:0];
    if (exp == 5'd31) return {half_word[15], 8'hff, fraction, 13'b0};
    if (exp != 0) return {half_word[15], 8'(exp) + 8'd112, fraction, 13'b0};
    if (fraction == 0) return {half_word[15], 31'b0};
    leading = 0;
    for (int bit_index = 0; bit_index < 10; ++bit_index) begin
      if (fraction[bit_index]) leading = bit_index;
    end
    big_exp = 8'(103 + leading);
    significand = 24'(fraction) << (23 - leading);
    return {half_word[15], big_exp, significand[22:0]};
  endfunction

  assign done = phase == Done;
  assign fault = phase == Fault;
  assign event_phase = phase;
  assign tile_groups = groups_per_row << 3;
  assign vector_groups = 16'(groups_per_row * Batch);
  assign tile_ops = CountBits'(tile_groups * Batch);
  assign beats = phase == LoadVector ? vector_groups
               : (format_q == 0 ? tile_groups : tile_groups >> 1);
  assign has_data = replies != removed;
  assign head = fifo[tile_slot + removed[AddrBits-1:0]];
  assign narrow_source = high_half ? head[127:64] : head[63:0];
  for (genvar lane = 0; lane < 4; ++lane) begin : gen_unpack
    wire [15:0] raw = narrow_source[16*lane +: 16];
    // Posit16 es=2 and BF16 widen by sign-preserving bit placement.
    assign narrowed[32*lane +: 32] = !Posit && format_q == 2 ? widen_half(raw) : {raw, 16'b0};
    wire [TagBits-1:0] output_chain = TagBits'((4 * int'(output_part[0]) + lane) * Batch
                                                     + (int'(output_part) >> 1));
    assign output_words[32*lane +: 32] = accum[output_chain];
  end
  assign active_row = issued[TagBits-1:0];
  // Reuse this weight group with every activation before consuming the beat.
  assign activation_index = VecBits'((int'(issued) / (8 * Batch)) * Batch + int'(issued) % Batch);
  assign last_batch_copy = int'(issued) % Batch == Batch - 1;
  assign mac_valid = phase == Weights && has_data && (stream_q || draining)
                   && (!PrefetchTiles || issued < tile_ops)
                   && (InterleaveChains ? !busy[active_row] : !(|busy));
  assign load_group = phase == LoadVector && has_data && (!Posit || cvt_ready);
  assign discard_beat = load_group || (mac_valid && last_batch_copy && (format_q == 0 || high_half));
  // Requests and replies remain in order across the tile boundary. One ring
  // holds both the current tile's last beats and the next tile's first beats.
  assign prefetch = PrefetchTiles && stream_q && (row_base + 16'd8 < row_count);
  assign read_limit = prefetch && phase != LoadVector ? beats << 1 : beats;
  assign can_issue_read = requests < read_limit && (requests - removed) < 16'(FifoDepth);
  assign can_read_weights = phase == Weights && (stream_q || !draining);
  assign write_ready = phase == OutputRows && (!Posit || store_ready);
  assign mem_we = PrefetchTiles ? write_ready : phase == OutputRows;
  assign mem_req = (phase == LoadVector && can_issue_read)
                || ((can_read_weights || (prefetch && phase == OutputRows)) && can_issue_read)
                || write_ready;
  wire [31:0] result_addr = output_q + (32'(row_base) * Batch << 2) + (32'(output_part) << 4);
  assign mem_addr = mem_we ? result_addr :
      (phase == LoadVector ? vector_q : matrix_q) + (32'(requests) << 4);
  assign mem_write = Posit ? store_data : output_words;

  assign cvt_valid = Posit && ((phase == LoadVector && has_data)
                    || (phase == OutputRows && !store_inflight && !store_ready));
  assign exchange_in = phase == LoadVector ? head : output_words;
  assign event_mac = mac_valid;
  assign event_exchange = cvt_valid && cvt_ready;
  ordered_mac #(.Posit(Posit), .RowBits(TagBits)) mac (
      .clk(clk), .rst_n(rst_n), .valid(mac_valid), .row(active_row),
      .a(format_q == 0 ? head : narrowed), .b(x_groups[activation_index]),
      .seed(accum[active_row]), .result_valid(mac_out_valid),
      .result_row(retired_row), .result(mac_result)
  );
  if (Posit) begin : gen_exchange
    posit_exchange exchange (
        .clk(clk), .rst_n(rst_n), .valid(cvt_valid), .to_posit(phase == LoadVector),
        .words(exchange_in), .ready(cvt_ready), .result_valid(cvt_out_valid), .result(exchange_out)
    );
  end else begin : gen_exchange_bypass
    assign cvt_ready = 1'b1;
    assign cvt_out_valid = 1'b0;
    assign exchange_out = '0;
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      phase <= Idle;
      requests <= '0;
      tile_slot <= '0;
      replies <= '0;
      removed <= '0;
      issued <= '0;
      finished <= '0;
      groups_per_row <= '0;
      row_count <= '0;
      row_base <= '0;
      matrix_q <= '0;
      vector_q <= '0;
      output_q <= '0;
      format_q <= '0;
      stream_q <= 1'b0;
      busy <= '0;
      draining <= 1'b0;
      high_half <= 1'b0;
      output_part <= '0;
      store_inflight <= 1'b0;
      store_ready <= 1'b0;
      store_data <= '0;
      for (int row = 0; row < 8 * Batch; ++row) accum[row] <= '0;
    end else begin
      if (mem_gnt && !mem_we) requests <= requests + 1'b1;
      if (mem_valid) begin
        fifo[tile_slot + replies[AddrBits-1:0]] <= mem_read;
        replies <= replies + 1'b1;
      end
      if (discard_beat) removed <= removed + 1'b1;
      case (phase)
        Idle, Done, Fault: if (start) begin
          if (m == 0 || m[2:0] != 0 || k == 0 || k > MaxK || k[1:0] != 0
              || (Posit ? format > 1 : format == 1)
              || (ForceCanonical && format != 0)
              || (matrix_addr[3:0] | vector_addr[3:0] | output_addr[3:0]) != 0) begin
            phase <= Fault;
          end else begin
            phase <= LoadVector;
            row_count <= m;
            row_base <= 0;
            groups_per_row <= k >> 2;
            matrix_q <= matrix_addr;
            vector_q <= vector_addr;
            output_q <= output_addr;
            format_q <= ForceCanonical ? 2'b00 : format;
            stream_q <= streaming;
            requests <= 0;
            tile_slot <= 0;
            replies <= 0;
            removed <= 0;
            issued <= 0;
            finished <= 0;
            busy <= 0;
            draining <= 0;
            high_half <= 0;
            output_part <= '0;
            store_inflight <= 0;
            store_ready <= 0;
            for (int row = 0; row < 8 * Batch; ++row) accum[row] <= 0;
          end
        end
        LoadVector: if (Posit ? cvt_out_valid : load_group) begin
          x_groups[finished[VecBits-1:0]] <= Posit ? exchange_out : head;
          finished <= finished + 1'b1;
          if (finished == CountBits'(vector_groups) - 1'b1) begin
            phase <= Weights;
            requests <= 0;
            replies <= 0;
            removed <= 0;
            finished <= 0;
          end
        end
        Weights: begin
          if (!stream_q) begin
            if (!draining && (replies - removed == FifoDepth || (replies == beats && has_data)))
              draining <= 1'b1;
            else if (draining && !has_data)
              draining <= 1'b0;
          end
          if (mac_valid) begin
            issued <= issued + 1'b1;
            busy[active_row] <= 1'b1;
            if (format_q != 0 && last_batch_copy) high_half <= !high_half;
          end
          if (mac_out_valid) begin
            accum[retired_row] <= mac_result;
            busy[retired_row] <= 1'b0;
            finished <= finished + 1'b1;
            if (finished == tile_ops - 1'b1) begin
              phase <= OutputRows;
              output_part <= '0;
            end
          end
        end
        OutputRows: begin
          if (event_exchange) store_inflight <= 1'b1;
          if (cvt_out_valid) begin
            store_ready <= 1'b1;
            store_data <= exchange_out;
          end
          if (mem_gnt && mem_we) begin
            store_ready <= 1'b0;
            store_inflight <= 1'b0;
            if (output_part != OutputBits'(2 * Batch - 1)) output_part <= output_part + 1'b1;
            else if (row_base + 16'd8 == row_count) phase <= Done;
            else begin
              phase <= Weights;
              row_base <= row_base + 16'd8;
              matrix_q <= matrix_q + (32'(beats) << 4);
              if (PrefetchTiles && stream_q) begin
                tile_slot <= tile_slot + AddrBits'(beats);
                requests <= requests - beats;
                replies <= replies - beats + 16'(mem_valid);
              end else begin
                requests <= 0;
                replies <= 0;
              end
              removed <= 0;
              issued <= 0;
              finished <= 0;
              draining <= 0;
              high_half <= 0;
              for (int row = 0; row < 8 * Batch; ++row) accum[row] <= 0;
            end
          end
        end
        default: phase <= Fault;
      endcase
    end
  end
endmodule
