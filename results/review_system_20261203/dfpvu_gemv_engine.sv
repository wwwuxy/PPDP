module dfpvu_gemv_engine (
    input  logic         clk_i, rst_ni, start_i,
    input  logic [63:0]  matrix_i, vector_i, output_i, command_i,
    output logic [63:0]  status_o,
    output logic         mem_req_o, mem_we_o,
    output logic [63:0]  mem_addr_o,
    output logic [127:0] mem_wdata_o,
    input  logic         mem_gnt_i, mem_valid_i,
    input  logic [127:0] mem_rdata_i
);
  localparam logic [63:0] MemBase = 64'h80000000;
  localparam logic [63:0] MemEnd = 64'h80100000;
  localparam logic [63:0] Signature = 64'h44504600;
  localparam logic [3:0] Exchange = 4'd7, Mac = 4'd11;
  localparam int MaxGroups = 256;
  localparam int TileRows = 8;
  typedef enum logic [2:0] {
    Idle, LoadVector, LoadTile, MacTile, EncodeResult, StoreResult, Complete, Fault
  } phase_t;
  phase_t phase_q;

  logic [63:0] vector_base_q, tile_base_q, output_base_q;
  logic [10:0] rows_q, row_q;
  logic [8:0] groups_q;
  logic [11:0] read_requested_q, issued_q, retired_q;
  logic [10:0] mac_index_q;
  logic [7:0] mac_k_q;
  logic [2:0] mac_row_q;
  logic output_half_q, input_full_q;
  logic [127:0] input_q, output_q;
  logic [127:0] float_input;
  logic [127:0] vector_posit [MaxGroups];
  logic [127:0] tile_posit [TileRows * MaxGroups];
  logic [31:0] accumulators [TileRows];
  logic [TileRows-1:0] dot_busy_q;

  logic [11:0] tile_beats, load_beats;
  logic loading, input_fire, response_valid, pvu_ready, pvu_valid;
  logic [31:0] request_tag, response_tag, dot_result;
  logic [3:0] request_op, response_op;
  logic [127:0] posit_a, posit_b, posit_response, float_response;
  logic [63:0] float_lane [4];
  logic [31:0] rows, reduction;

  function automatic logic valid_region(logic [63:0] base, logic [63:0] bytes);
    return base >= MemBase && base < MemEnd && base[3:0] == 0 && bytes <= MemEnd - base;
  endfunction

  assign rows = command_i[31:0];
  assign reduction = command_i[63:32];
  assign tile_beats = {groups_q, 3'b000};
  assign load_beats = phase_q == LoadVector ? {3'b0, groups_q} : tile_beats;
  assign loading = phase_q == LoadVector || phase_q == LoadTile;
  assign input_fire = pvu_ready && pvu_valid;
  // The SRAM response arrives in one cycle. Reserve the skid slot if
  // conversion stalls, otherwise read the next beat during acceptance.
  assign mem_req_o = (loading && read_requested_q < load_beats && (!pvu_valid || pvu_ready))
                     || phase_q == StoreResult;
  assign float_input = input_full_q ? input_q : mem_rdata_i;

  always_comb begin
    case (phase_q)
      Idle: status_o = Signature;
      Complete: status_o = Signature + 64'd2;
      Fault: status_o = Signature + 64'd3;
      default: status_o = Signature + 64'd1;
    endcase
    mem_we_o = phase_q == StoreResult;
    mem_wdata_o = output_q;
    case (phase_q)
      LoadVector: mem_addr_o = vector_base_q + {48'b0, read_requested_q, 4'b0};
      LoadTile: mem_addr_o = tile_base_q + {48'b0, read_requested_q, 4'b0};
      default: mem_addr_o = output_base_q + {51'b0, row_q, 2'b0} + (output_half_q ? 64'd16 : 64'd0);
    endcase

    pvu_valid = 1'b0;
    request_op = Exchange;
    request_tag = {20'b0, issued_q};
    posit_a = '0;
    posit_b = '0;
    if (loading) begin
      pvu_valid = input_full_q || mem_valid_i;
    end else if (phase_q == MacTile) begin
      pvu_valid = issued_q < tile_beats && !dot_busy_q[mac_row_q];
      request_op = Mac;
      request_tag = {29'b0, mac_row_q};
      posit_a = tile_posit[mac_index_q];
      posit_b = vector_posit[mac_k_q];
    end else if (phase_q == EncodeResult) begin
      pvu_valid = issued_q == 0;
      for (int lane = 0; lane < 4; lane++) begin
        posit_a[32*lane +: 32] = accumulators[{output_half_q, 2'(lane)}];
      end
    end
  end

  PvuTop arithmetic (
      .clock(clk_i), .reset(!rst_ni),
      .io_in_valid(pvu_valid), .io_in_ready(pvu_ready), .io_in_tag(request_tag),
      .io_out_valid(response_valid), .io_out_ready(1'b1),
      .io_out_tag(response_tag), .io_out_op(response_op),
      .io_op(request_op), .io_Isposit(!loading), .io_Outposit(phase_q != EncodeResult),
      .io_float_mode(3'd3), .io_float_posit(phase_q != EncodeResult),
      .io_src_posit_width(6'd32), .io_dst_posit_width(6'd32), .io_vector_size(3'd4),
      .io_posit_i1_0(posit_a[31:0]), .io_posit_i1_1(posit_a[63:32]),
      .io_posit_i1_2(posit_a[95:64]), .io_posit_i1_3(posit_a[127:96]),
      .io_posit_i2_0(posit_b[31:0]), .io_posit_i2_1(posit_b[63:32]),
      .io_posit_i2_2(posit_b[95:64]), .io_posit_i2_3(posit_b[127:96]),
      .io_posit_i3(accumulators[mac_row_q]),
      .io_float_i_0({32'b0, float_input[31:0]}), .io_float_i_1({32'b0, float_input[63:32]}),
      .io_float_i_2({32'b0, float_input[95:64]}), .io_float_i_3({32'b0, float_input[127:96]}),
      .io_float_i2_0('0), .io_float_i2_1('0), .io_float_i2_2('0), .io_float_i2_3('0),
      .io_posit_o_0(posit_response[31:0]), .io_posit_o_1(posit_response[63:32]),
      .io_posit_o_2(posit_response[95:64]), .io_posit_o_3(posit_response[127:96]),
      .io_float_o_0(float_lane[0]), .io_float_o_1(float_lane[1]),
      .io_float_o_2(float_lane[2]), .io_float_o_3(float_lane[3]),
      .io_posit_dot_o(dot_result), .io_float_dot_o(),
      .io_int_o_0(), .io_int_o_1(), .io_int_o_2(), .io_int_o_3()
  );

  for (genvar lane = 0; lane < 4; lane++) begin : gen_result_words
    assign float_response[32*lane +: 32] = float_lane[lane][31:0];
  end

  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      phase_q <= Idle;
      vector_base_q <= '0;
      tile_base_q <= '0;
      output_base_q <= '0;
      rows_q <= '0;
      row_q <= '0;
      groups_q <= '0;
      read_requested_q <= '0;
      issued_q <= '0;
      retired_q <= '0;
      mac_index_q <= '0;
      mac_k_q <= '0;
      mac_row_q <= '0;
      output_half_q <= '0;
      input_full_q <= '0;
      input_q <= '0;
      output_q <= '0;
      dot_busy_q <= '0;
      for (int i = 0; i < TileRows; i++) accumulators[i] <= '0;
    end else begin
      case (phase_q)
        Idle, Complete, Fault: begin
          if (start_i) begin
            if (rows == 0 || rows > 1024 || rows[2:0] != 0
                || reduction == 0 || reduction > 1024 || reduction[1:0] != 0
                || !valid_region(matrix_i, 64'(rows) * 64'(reduction) * 64'd4)
                || !valid_region(vector_i, 64'(reduction) * 64'd4)
                || !valid_region(output_i, 64'(rows) * 64'd4)) begin
              phase_q <= Fault;
            end else begin
              phase_q <= LoadVector;
              vector_base_q <= vector_i;
              tile_base_q <= matrix_i;
              output_base_q <= output_i;
              rows_q <= rows[10:0];
              row_q <= '0;
              groups_q <= reduction[10:2];
              read_requested_q <= '0;
              issued_q <= '0;
              retired_q <= '0;
            end
          end
        end
        LoadVector, LoadTile: begin
          if (mem_gnt_i) read_requested_q <= read_requested_q + 12'd1;
          input_full_q <= pvu_valid && !pvu_ready;
          if (mem_valid_i && !pvu_ready) input_q <= mem_rdata_i;
          if (input_fire) issued_q <= issued_q + 12'd1;
          if (response_valid) begin
            if (phase_q == LoadVector) vector_posit[retired_q[7:0]] <= posit_response;
            else tile_posit[retired_q[10:0]] <= posit_response;
            retired_q <= retired_q + 12'd1;
            if (retired_q == load_beats - 12'd1) begin
              read_requested_q <= '0;
              issued_q <= '0;
              retired_q <= '0;
              if (phase_q == LoadVector) begin
                phase_q <= LoadTile;
              end else begin
                phase_q <= MacTile;
                mac_index_q <= '0;
                mac_k_q <= '0;
                mac_row_q <= '0;
                dot_busy_q <= '0;
                for (int i = 0; i < TileRows; i++) accumulators[i] <= '0;
              end
            end
          end
        end
        MacTile: begin
          if (input_fire) begin
            issued_q <= issued_q + 12'd1;
            dot_busy_q[mac_row_q] <= 1'b1;
            mac_row_q <= mac_row_q + 3'd1;
            if (mac_row_q == 3'd7) begin
              mac_k_q <= mac_k_q + 8'd1;
              mac_index_q <= {3'b0, mac_k_q} + 11'd1;
            end else begin
              mac_index_q <= mac_index_q + {2'b0, groups_q};
            end
          end
          if (response_valid) begin
            accumulators[response_tag[2:0]] <= dot_result;
            dot_busy_q[response_tag[2:0]] <= 1'b0;
            retired_q <= retired_q + 12'd1;
            if (retired_q == tile_beats - 12'd1) begin
              phase_q <= EncodeResult;
              issued_q <= '0;
              output_half_q <= 1'b0;
            end
          end
        end
        EncodeResult: begin
          if (input_fire) issued_q <= 12'd1;
          if (response_valid) begin
            output_q <= float_response;
            phase_q <= StoreResult;
          end
        end
        StoreResult: begin
          if (mem_gnt_i) begin
            issued_q <= '0;
            if (!output_half_q) begin
              phase_q <= EncodeResult;
              output_half_q <= 1'b1;
            end else if (row_q + 11'd8 == rows_q) begin
              phase_q <= Complete;
            end else begin
              phase_q <= LoadTile;
              retired_q <= '0;
              row_q <= row_q + 11'd8;
              tile_base_q <= tile_base_q + {48'b0, tile_beats, 4'b0};
            end
          end
        end
        default: phase_q <= Fault;
      endcase
      if (loading && input_full_q && mem_valid_i) phase_q <= Fault;
      if (response_valid && response_op != (phase_q == MacTile ? Mac : Exchange)) phase_q <= Fault;
    end
  end
endmodule
