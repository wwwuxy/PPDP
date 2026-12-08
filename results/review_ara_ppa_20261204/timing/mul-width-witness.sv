module mul_width_witness;
  logic [31:0] a, b, c;
  logic [31:0] result;

  Posit32MulAdd dut(
    .io_multiplicand_i(a),
    .io_multiplier_i(b),
    .io_accumulator_i(c),
    .io_posit_o(result)
  );

  initial begin
    a = 32'h44000000;
    b = 32'h44000000;
    c = 32'h00000000;
    #1;
    $display("a=%08x b=%08x c=%08x rawProduct=%014x rawProduct_bit55=%0d result=%08x",
             a, b, c, dut.rawProduct, dut.rawProduct[55], result);
    if (dut.rawProduct[55] !== 1'b1 || result !== 32'h49000000)
      $fatal(1, "1.5 * 1.5 + 0.0 must exercise product bit 55 and encode Posit32 2.25");
    $finish;
  end
endmodule
