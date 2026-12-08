module Quire512Update (
    input  logic [31:0]  a_i, b_i,
    input  logic [511:0] state_i,
    output logic [511:0] state_o
);
  localparam logic [511:0] QuireNaR = {1'b1, 511'b0};
  localparam logic [31:0] PositNaR = 32'h80000000;
  logic sa, sb;
  logic [7:0] decoded_ea, decoded_eb;
  logic [27:0] decoded_fa, decoded_fb;
  PositDecode_2 decode_a(.io_posit_0(a_i), .io_Sign_0(sa),
                        .io_Exp_0(decoded_ea), .io_Frac_0(decoded_fa));
  PositDecode_2 decode_b(.io_posit_0(b_i), .io_Sign_0(sb),
                        .io_Exp_0(decoded_eb), .io_Frac_0(decoded_fb));

  // Use the same extreme encoding correction as DFPVU's raw P32 FMA.
  wire extreme_a = a_i == 32'h7fffffff || a_i == 32'h80000001;
  wire extreme_b = b_i == 32'h7fffffff || b_i == 32'h80000001;
  wire [27:0] fa = extreme_a ? 28'h8000000 : decoded_fa;
  wire [27:0] fb = extreme_b ? 28'h8000000 : decoded_fb;
  wire signed [9:0] ea = extreme_a ? 10'sd120 : $signed({{2{decoded_ea[7]}}, decoded_ea});
  wire signed [9:0] eb = extreme_b ? 10'sd120 : $signed({{2{decoded_eb[7]}}, decoded_eb});

  // Each significand has 27 fractional bits. The extra 54 fractional
  // places avoid a right shifter and are zero for every finite aligned product.
  wire [8:0] offset = 9'(ea + eb + 10'sd240);
  wire [55:0] fraction_product = fa * fb;
  wire [565:0] aligned = {510'b0, fraction_product} << offset;
  wire [511:0] magnitude = aligned[565:54];
  wire negative = (sa ^ sb) && (|magnitude);
  wire [511:0] addend = negative ? ~magnitude + 512'd1 : magnitude;
  wire [511:0] sum = state_i + addend;
  wire overflow = state_i[511] == negative && sum[511] != negative;
  assign state_o = a_i == PositNaR || b_i == PositNaR || state_i == QuireNaR || overflow
                   ? QuireNaR : sum;
endmodule

module Ordered32Accumulator (
    input  logic        clk_i, clear_i, enable_i,
    input  logic [31:0] a_i, b_i,
    output logic [31:0] state_o
);
  wire [31:0] next_state;
  Posit32MulAdd update(.io_multiplicand_i(a_i), .io_multiplier_i(b_i),
                       .io_accumulator_i(state_o), .io_posit_o(next_state));
  always_ff @(posedge clk_i) begin
    if (clear_i) state_o <= '0;
    else if (enable_i) state_o <= next_state;
  end
endmodule

module Quire512Accumulator (
    input  logic         clk_i, clear_i, enable_i,
    input  logic [31:0]  a_i, b_i,
    output logic [511:0] state_o
);
  wire [511:0] next_state;
  Quire512Update update(.a_i(a_i), .b_i(b_i), .state_i(state_o), .state_o(next_state));
  always_ff @(posedge clk_i) begin
    if (clear_i) state_o <= '0;
    else if (enable_i) state_o <= next_state;
  end
endmodule

module UpdateProbe (
    input  logic         clk_i, clear_i, enable_i,
    input  logic [31:0]  a_i, b_i, p32_i,
    input  logic [511:0] quire_i,
    output logic [31:0]  p32_o, ordered_state_o,
    output logic [511:0] quire_o, quire_state_o
);
  Quire512Update quire(.a_i(a_i), .b_i(b_i), .state_i(quire_i), .state_o(quire_o));
  Posit32MulAdd p32(.io_multiplicand_i(a_i), .io_multiplier_i(b_i),
                   .io_accumulator_i(p32_i), .io_posit_o(p32_o));
  Quire512Accumulator quire_state(.clk_i(clk_i), .clear_i(clear_i), .enable_i(enable_i),
                                  .a_i(a_i), .b_i(b_i), .state_o(quire_state_o));
  Ordered32Accumulator ordered_state(.clk_i(clk_i), .clear_i(clear_i), .enable_i(enable_i),
                                      .a_i(a_i), .b_i(b_i), .state_o(ordered_state_o));
endmodule
