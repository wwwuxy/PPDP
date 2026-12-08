// The original DFPVU IEEE binary32 exchange on its own request pipeline.
module posit_exchange (
    input logic clk, rst_n, valid, to_posit,
    input logic [127:0] words,
    output logic ready, result_valid,
    output logic [127:0] result
);
  logic [63:0] fp [4];
  logic [127:0] posit_result;
  PvuTop conversion (
      .clock(clk), .reset(!rst_n), .io_in_valid(valid), .io_in_ready(ready),
      .io_in_tag('0), .io_out_ready(1'b1), .io_out_valid(result_valid),
      .io_out_op(), .io_out_tag(), .io_op(4'd7),
      .io_Isposit(!to_posit), .io_Outposit(to_posit), .io_float_mode(3'd3),
      .io_float_posit(to_posit), .io_src_posit_width(6'd32),
      .io_dst_posit_width(6'd32), .io_vector_size(3'd4),
      .io_posit_i1_0(words[31:0]), .io_posit_i1_1(words[63:32]),
      .io_posit_i1_2(words[95:64]), .io_posit_i1_3(words[127:96]),
      .io_posit_i2_0('0), .io_posit_i2_1('0), .io_posit_i2_2('0), .io_posit_i2_3('0),
      .io_posit_i3('0),
      .io_float_i_0({32'b0, words[31:0]}), .io_float_i_1({32'b0, words[63:32]}),
      .io_float_i_2({32'b0, words[95:64]}), .io_float_i_3({32'b0, words[127:96]}),
      .io_float_i2_0('0), .io_float_i2_1('0), .io_float_i2_2('0), .io_float_i2_3('0),
      .io_posit_o_0(posit_result[31:0]), .io_posit_o_1(posit_result[63:32]),
      .io_posit_o_2(posit_result[95:64]), .io_posit_o_3(posit_result[127:96]),
      .io_float_o_0(fp[0]), .io_float_o_1(fp[1]), .io_float_o_2(fp[2]), .io_float_o_3(fp[3]),
      .io_posit_dot_o(), .io_float_dot_o(),
      .io_int_o_0(), .io_int_o_1(), .io_int_o_2(), .io_int_o_3()
  );
  assign result = to_posit ? posit_result : {fp[3][31:0], fp[2][31:0], fp[1][31:0], fp[0][31:0]};
endmodule
