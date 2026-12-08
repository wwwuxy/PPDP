set platform $::env(PPA_PLATFORM)
set period $::env(PPA_PERIOD)
set_thread_count 4
sta::set_thread_count 1
read_liberty [file join $platform Nangate45_typ.lib]
read_lef [file join $platform Nangate45_tech.lef]
read_lef [file join $platform Nangate45_stdcell.lef]
read_verilog netlist.v
link_design $::env(PPA_TOP)
create_clock -name gemv_clock -period $period [get_ports clk]
set data_inputs [lsearch -inline -all -not -exact [all_inputs] [get_ports clk]]
set data_inputs [lsearch -inline -all -not -exact $data_inputs [get_ports rst_n]]
set_input_delay 0 -clock gemv_clock $data_inputs
set_output_delay 0 -clock gemv_clock [all_outputs]
set_false_path -from [get_ports {clk rst_n}]

source [file join $platform Nangate45.rc]
set_wire_rc -signal -layer metal3
set_wire_rc -clock -layer metal6
set_dont_use {CLKBUF_* AOI211_X1 OAI211_X1}
initialize_floorplan -site FreePDK45_38x28_10R_NP_162NW_34O \
    -utilization 40 -aspect_ratio 1 -core_space 10
source [file join $platform Nangate45.tracks]
place_pins -hor_layers metal3 -ver_layers metal2
remove_buffers
global_placement -density 0.50 -pad_left 1 -pad_right 1
estimate_parasitics -placement
repair_design -slew_margin 10 -cap_margin 10
repair_tie_fanout -separation 5 LOGIC0_X1/Z
repair_tie_fanout -separation 5 LOGIC1_X1/Z
detailed_placement
repair_clock_inverters
clock_tree_synthesis -root_buf BUF_X4 -buf_list BUF_X4 \
    -sink_clustering_enable -sink_clustering_max_diameter 100
set_propagated_clock [all_clocks]
repair_clock_nets
detailed_placement
if {[info exists ::env(PPA_HOLD_REPAIR)]} {
    estimate_parasitics -placement
    repair_timing -hold -hold_margin 0.10 -max_buffer_percent 10
    detailed_placement
}
check_placement -verbose
set_global_routing_layer_adjustment metal2-metal10 0.5
set_routing_layers -signal metal2-metal10 -clock metal6-metal10
global_route -guide_file route.guide -congestion_iterations 100
estimate_parasitics -global_routing
report_clock_properties
report_worst_slack -max -digits 6
report_worst_slack -min -digits 6
report_check_types -max_slew -max_capacitance -max_fanout -violators
report_design_area
write_db grt.odb
write_verilog grt.v
exit
