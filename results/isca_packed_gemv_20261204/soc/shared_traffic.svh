  `define PACKED_SOC dut.i_ara_soc
  integer traffic_fd;
  initial begin
    traffic_fd = $fopen("shared-traffic.csv", "w");
    if (traffic_fd == 0) $fatal(1, "Cannot open shared traffic trace");
    $fdisplay(traffic_fd, "cycle,axi_grant,axi_write,engine_grant,engine_write,ara_busy");
  end
  always @(posedge clk_i) begin
    if (rst_ni) begin
      $fdisplay(traffic_fd, "%0d,%0d,%0d,%0d,%0d,%0d",
        `PACKED_SOC.i_system.i_ariane.cycles, `PACKED_SOC.@L2_GRANT@, `PACKED_SOC.l2_we,
        `PACKED_SOC.engine_gnt, `PACKED_SOC.engine_we, !`PACKED_SOC.i_system.i_ara.ara_idle);
    end
  end
  final $fclose(traffic_fd);
  `undef PACKED_SOC
