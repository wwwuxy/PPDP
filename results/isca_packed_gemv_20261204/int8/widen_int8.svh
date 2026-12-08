  function automatic logic [31:0] widen_int8(input logic [7:0] code, row_exponent);
    logic [7:0] magnitude, exponent;
    logic [23:0] significand;
    int leading, unbiased_exponent, scale;
    if (code == 0) return '0;
    magnitude = code[7] ? -code : code;
    leading = 0;
    for (int bit_index = 0; bit_index < 8; ++bit_index) begin
      if (magnitude[bit_index]) leading = bit_index;
    end
    scale = int'($signed(row_exponent));
    unbiased_exponent = scale + leading;
    if (unbiased_exponent > 127) return {code[7], 8'hff, 23'b0};
    if (unbiased_exponent < -126) begin
      significand = 24'(magnitude) << (scale + 149);
      return {code[7], 8'b0, significand[22:0]};
    end
    exponent = 8'(unbiased_exponent + 127);
    significand = 24'(magnitude) << (23 - leading);
    return {code[7], exponent, significand[22:0]};
  endfunction
