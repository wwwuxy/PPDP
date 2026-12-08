// Four ordered fused steps. Both formats share the same registers and row tags.
module ordered_mac #(
    parameter bit Posit = 1,
    parameter int RowBits = 3
) (
    input logic clk, rst_n, valid,
    input logic [RowBits-1:0] row,
    input logic [127:0] a, b,
    input logic [31:0] seed,
    output logic result_valid,
    output logic [RowBits-1:0] result_row,
    output logic [31:0] result
);
  wire live [5];
  wire [127:0] a_q [4], b_q [4];
  wire [31:0] acc [5];
  wire [RowBits-1:0] tags [5];

  assign live[0] = valid;
  assign acc[0] = seed;
  assign tags[0] = row;
  assign a_q[0] = a;
  assign b_q[0] = b;
  assign result_valid = live[4];
  assign result_row = tags[4];
  assign result = acc[4];

  for (genvar stage = 0; stage < 4; ++stage) begin : gen_stage
    wire [31:0] x = a_q[stage][32*stage +: 32];
    wire [31:0] y = b_q[stage][32*stage +: 32];
    logic [31:0] fused;
    logic valid_q;
    logic [31:0] result_q;
    logic [RowBits-1:0] tag_q;
    assign live[stage+1] = valid_q;
    assign acc[stage+1] = result_q;
    assign tags[stage+1] = tag_q;
    if (Posit) begin : gen_posit
      Posit32MulAdd fma(.io_multiplicand_i(x), .io_multiplier_i(y),
                        .io_accumulator_i(acc[stage]), .io_posit_o(fused));
    end else begin : gen_ieee
      fpnew_fma #(.FpFormat(fpnew_pkg::FP32), .NumPipeRegs(0)) fma (
        .clk_i(clk), .rst_ni(rst_n), .operands_i({acc[stage], y, x}),
        .is_boxed_i(3'b111), .rnd_mode_i(fpnew_pkg::RNE), .op_i(fpnew_pkg::FMADD),
        .op_mod_i(1'b0), .tag_i(1'b0), .mask_i(1'b1), .aux_i(1'b0),
        .in_valid_i(live[stage]), .in_ready_o(), .flush_i(1'b0),
        .result_o(fused), .status_o(), .extension_bit_o(), .tag_o(),
        .mask_o(), .aux_o(), .out_valid_o(), .out_ready_i(1'b1), .busy_o()
      );
    end
    always_ff @(posedge clk or negedge rst_n) begin
      if (!rst_n) begin
        valid_q <= 1'b0;
        result_q <= '0;
        tag_q <= '0;
      end else begin
        valid_q <= live[stage];
        if (live[stage]) begin
          result_q <= fused;
          tag_q <= tags[stage];
        end
      end
    end
    if (stage < 3) begin : gen_carry
      logic [127:0] left_q, right_q;
      assign a_q[stage+1] = left_q;
      assign b_q[stage+1] = right_q;
      always_ff @(posedge clk) begin
        if (live[stage]) begin
          left_q <= a_q[stage];
          right_q <= b_q[stage];
        end
      end
    end
  end
endmodule
