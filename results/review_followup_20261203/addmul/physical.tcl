set output [file normalize [file join [file dirname [info script]] ..]]
set platform [file normalize [file join $output ../../../software/openroad_src/test/Nangate45]]
set target $::env(DFPVU_ADDMUL_TARGET)
if {$target ni {dfpvu fpnew-retry}} {error "unknown endpoint"}
set work [file join $output local addmul-$target]
source [file join $output physical timing-guards.tcl]
set_thread_count 4
sta::set_thread_count 1
read_liberty [file join $platform Nangate45_typ.lib]
read_lef [file join $platform Nangate45_tech.lef]
read_lef [file join $platform Nangate45_stdcell.lef]
read_verilog [file join $work BenchAddMul-tied.v]
link_design BenchAddMul
set period 45.0
create_clock -name dfpvu_vclk -period $period [get_ports clock]
set data_inputs [lsearch -inline -all -not -exact [all_inputs] [get_ports clock]]
set data_inputs [lsearch -inline -all -not -exact $data_inputs [get_ports reset]]
set_input_delay [expr {$period * 0.20}] -clock dfpvu_vclk $data_inputs
set_output_delay [expr {$period * 0.20}] -clock dfpvu_vclk [all_outputs]
set_false_path -from [get_ports {clock reset}]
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
check_placement -verbose

set_global_routing_layer_adjustment metal2-metal10 0.5
set_routing_layers -signal metal2-metal10 -clock metal6-metal10
global_route -guide_file [file join $work route.guide] -congestion_iterations 100
estimate_parasitics -global_routing
assert_timing_boundary
puts "DFPVU_ADDMUL_PHYSICAL target=$target stage=grt period_ns=$period"
report_clock_properties
report_worst_slack -min -digits 6
report_worst_slack -max -digits 6
report_clock_min_period
report_check_types -max_slew -max_capacitance -max_fanout -violators
report_design_area
write_db [file join $work grt.odb]
exit
