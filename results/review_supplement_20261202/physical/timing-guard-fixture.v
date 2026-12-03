module guard_top(input clock, input data, output result);
  wire q;
  DFF_X1 r0 (.CK(clock), .D(data), .Q(q), .QN());
  DFF_X1 r1 (.CK(clock), .D(q), .Q(result), .QN());
endmodule
module guard_no_path(input clock, input data, output result);
  DFF_X1 r0 (.CK(clock), .D(data), .Q(result), .QN());
endmodule
