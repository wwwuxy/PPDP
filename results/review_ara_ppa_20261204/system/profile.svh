  // A passive testbench observer, clocked alongside CVA6's commit trace.
  `define SOC dut.i_ara_soc
  `define CPU `SOC.i_system.i_ariane
  `define ARA `SOC.i_system.i_ara
  `define LSU `ARA.i_vlsu
  `define ENG `SOC.accelerator

  logic [NrLanes-1:0] vrf_read, vrf_write, operand_consumed;
  for (genvar lane = 0; lane < NrLanes; lane++) begin : gen_profile_lane
    assign vrf_read[lane] = |`ARA.gen_lanes[lane].i_lane.vrf_operand_valid;
    assign vrf_write[lane] = |(`ARA.gen_lanes[lane].i_lane.vrf_req &
                              `ARA.gen_lanes[lane].i_lane.vrf_wen);
    assign operand_consumed[lane] = |(`ARA.gen_lanes[lane].i_lane.mfpu_operand_valid &
                                     `ARA.gen_lanes[lane].i_lane.mfpu_operand_ready);
  end

  integer profile_fd;
  initial begin
    profile_fd = $fopen("events.csv", "w");
    if (profile_fd == 0) $fatal(1, "Cannot open events.csv");
    $fdisplay(profile_fd, "cycle,sram_req,sram_we,ara_busy,cpu_ara_valid,cpu_ara_ready,sequencer_valid,sequencer_ready,rvv_ar,rvv_r,rvv_w,rvv_load_complete,vrf_read_lanes,vrf_write_lanes,mfpu_consume_lanes,engine_phase,engine_req,engine_gnt,engine_we,engine_rvalid,pvu_valid,pvu_ready,pvu_out,engine_row_dep");
  end
  always @(posedge clk_i) begin
    if (rst_ni) begin
      $fdisplay(profile_fd, "%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d",
        `CPU.cycles, `SOC.l2_req, `SOC.l2_we, !`ARA.ara_idle,
        `ARA.acc_req_i.acc_req.req_valid, `ARA.acc_resp_o.acc_resp.req_ready,
        `ARA.ara_req_valid, `ARA.ara_req_ready,
        `LSU.axi_req.ar_valid && `LSU.axi_resp.ar_ready,
        `LSU.axi_resp.r_valid && `LSU.axi_req.r_ready,
        `LSU.axi_req.w_valid && `LSU.axi_resp.w_ready, `ARA.load_complete,
        $countones(vrf_read), $countones(vrf_write), $countones(operand_consumed),
        `ENG.phase_q, `SOC.engine_req, `SOC.engine_gnt, `SOC.engine_we, `SOC.engine_rvalid,
        `ENG.pvu_valid, `ENG.pvu_ready, `ENG.response_valid,
        (`ENG.phase_q == 3 && `ENG.issued_q < `ENG.tile_beats &&
         `ENG.dot_busy_q[`ENG.mac_row_q]));
    end
  end
  final $fclose(profile_fd);

  `undef SOC
  `undef CPU
  `undef ARA
  `undef LSU
  `undef ENG
