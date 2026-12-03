module FPnew32x4 (
  input logic clock, reset, io_in_valid, io_out_ready,
  output logic io_in_ready, io_out_valid,
  input logic [31:0] io_in_tag,
  input logic [3:0] io_op,
  input logic [2:0] io_vector_size,
  input logic [31:0] io_posit_i1_0, io_posit_i1_1, io_posit_i1_2, io_posit_i1_3,
  input logic [31:0] io_posit_i2_0, io_posit_i2_1, io_posit_i2_2, io_posit_i2_3,
  output logic [31:0] io_posit_o_0, io_posit_o_1, io_posit_o_2, io_posit_o_3,
  output logic [31:0] io_out_tag,
  output logic [3:0] io_out_op,
  output logic [4:0] flags_0, flags_1, flags_2, flags_3,
  output logic [3:0] lane_in_fire, lane_out_fire,
  output logic [31:0] lane_in_tag, lane_out_tag_0, lane_out_tag_1, lane_out_tag_2, lane_out_tag_3,
  output logic adapter_error
);
  localparam fpnew_pkg::fpu_implementation_t Impl = '{
    PipeRegs: '{'{4,0,0,0,0,0}, '{default:0}, '{default:0}, '{default:0}, '{default:0}},
    UnitTypes: '{'{default:fpnew_pkg::PARALLEL}, '{default:fpnew_pkg::DISABLED},
                 '{default:fpnew_pkg::DISABLED}, '{default:fpnew_pkg::DISABLED},
                 '{default:fpnew_pkg::DISABLED}},
    PipeConfig: fpnew_pkg::DISTRIBUTED
  };
  localparam int Depth = 8;
  logic q_valid;
  logic [31:0] q_tag;
  logic [3:0] q_op, sent;
  logic [3:0][31:0] q_a, q_b;
  logic [2:0] head, tail;
  logic [3:0] count;
  logic [Depth-1:0] occupied;
  logic [Depth-1:0][3:0] done;
  logic [Depth-1:0][31:0] tags;
  logic [Depth-1:0][3:0] ops;
  logic [Depth-1:0][3:0][31:0] results;
  logic [Depth-1:0][3:0][4:0] status;
  logic [3:0] f_in_ready, f_out_valid, f_out_ready;
  logic [3:0][31:0] f_result, f_tag;
  fpnew_pkg::status_t [3:0] f_status;
  logic [3:0][2:0] match_slot;
  logic [3:0] found;
  logic [3:0] active_mask;
  logic q_complete, enqueue, dequeue;

  assign active_mask = (4'b1111 >> (4-io_vector_size));
  assign q_complete = q_valid && (&(sent | lane_in_fire));
  assign io_in_ready = (!q_valid || q_complete) && (count < Depth || dequeue) && !reset;
  assign io_out_valid = occupied[head] && (&done[head]) && !reset;
  assign enqueue = io_in_valid && io_in_ready;
  assign dequeue = io_out_valid && io_out_ready;
  assign io_out_tag = tags[head];
  assign io_out_op = ops[head];
  assign {io_posit_o_3,io_posit_o_2,io_posit_o_1,io_posit_o_0} = results[head];
  assign {flags_3,flags_2,flags_1,flags_0} = status[head];
  assign lane_in_tag = q_tag;
  assign {lane_out_tag_3,lane_out_tag_2,lane_out_tag_1,lane_out_tag_0} = f_tag;

  for (genvar lane=0; lane<4; lane++) begin : g_lane
    logic [2:0][31:0] operands;
    assign operands = q_op == 1 ? {q_b[lane],q_a[lane],32'b0} : {32'b0,q_b[lane],q_a[lane]};
    assign lane_in_fire[lane] = q_valid && !sent[lane] && f_in_ready[lane];
    assign lane_out_fire[lane] = f_out_valid[lane] && f_out_ready[lane];
    always_comb begin
      found[lane]=0;
      match_slot[lane]=0;
      for (int slot=0; slot<Depth; slot++) begin
        if (occupied[slot] && tags[slot] == f_tag[lane]) begin
          found[lane]=1;
          match_slot[lane]=3'(slot);
        end
      end
    end
    // A result slot is reserved at external acceptance, before lane dispatch.
    // Unknown responses are consumed and set an error rather than hiding a hang.
    assign f_out_ready[lane] = 1'b1;
    fpnew_top #(.Features(fpnew_pkg::RV32F), .Implementation(Impl),
                .TagType(logic [31:0]), .EnableSIMDMask(1'b0)) fpu (
      .clk_i(clock), .rst_ni(!reset), .hart_id_i(32'b0), .operands_i(operands),
      .rnd_mode_i(fpnew_pkg::RNE), .op_i(q_op == 1 ? fpnew_pkg::ADD : fpnew_pkg::MUL),
      .op_mod_i(1'b0), .src_fmt_i(fpnew_pkg::FP32), .dst_fmt_i(fpnew_pkg::FP32),
      .int_fmt_i(fpnew_pkg::INT32), .vectorial_op_i(1'b0), .tag_i(q_tag), .simd_mask_i(1'b1),
      .in_valid_i(q_valid && !sent[lane]), .in_ready_o(f_in_ready[lane]), .flush_i(1'b0),
      .result_o(f_result[lane]), .status_o(f_status[lane]), .tag_o(f_tag[lane]),
      .out_valid_o(f_out_valid[lane]), .out_ready_i(f_out_ready[lane]), .busy_o()
    );
  end

  always_ff @(posedge clock) begin
    if (reset) begin
      q_valid<=0; q_tag<=0; q_op<=0; q_a<='0; q_b<='0; sent<=0;
      head<=0; tail<=0; count<=0; occupied<='0; done<='0;
      tags<='0; ops<='0; results<='0; status<='0; adapter_error<=0;
    end else begin
      if (q_complete) q_valid<=0;
      else sent<=sent|lane_in_fire;
      case ({enqueue,dequeue})
        2'b10: count<=count+1'b1;
        2'b01: count<=count-1'b1;
        default: ;
      endcase
      if (dequeue) begin
        occupied[head]<=0;
        head<=head+1'b1;
      end
      if (enqueue) begin
        q_valid<=1; q_tag<=io_in_tag; q_op<=io_op;
        q_a<={io_posit_i1_3,io_posit_i1_2,io_posit_i1_1,io_posit_i1_0};
        q_b<={io_posit_i2_3,io_posit_i2_2,io_posit_i2_1,io_posit_i2_0};
        sent<=~active_mask;
        occupied[tail]<=1; tags[tail]<=io_in_tag; ops[tail]<=io_op;
        done[tail]<=~active_mask; results[tail]<='0; status[tail]<='0;
        tail<=tail+1'b1;
        if (io_vector_size<1 || io_vector_size>4 || (io_op!=1 && io_op!=3)) adapter_error<=1;
      end
      for (int lane=0; lane<4; lane++) begin
        if (lane_out_fire[lane]) begin
          if (!found[lane] || done[match_slot[lane]][lane]) adapter_error<=1;
          else begin
            results[match_slot[lane]][lane]<=f_result[lane];
            status[match_slot[lane]][lane]<=f_status[lane];
            done[match_slot[lane]][lane]<=1;
          end
        end
      end
    end
  end
endmodule
