set platform $::env(PPA_PLATFORM)
set period $::env(PPA_PERIOD)
set_thread_count 2
sta::set_thread_count 1
read_liberty [file join $platform Nangate45_typ.lib]
set use_grt [expr {[info exists ::env(PPA_STAGE)] && $::env(PPA_STAGE) eq "grt"}]
if {$use_grt} {
    read_db grt.odb
} else {
    read_lef [file join $platform Nangate45_tech.lef]
    read_lef [file join $platform Nangate45_stdcell.lef]
    read_verilog netlist.v
    link_design $::env(PPA_TOP)
}
create_clock -name gemv_clock -period $period [get_ports clk]
set data_inputs [lsearch -inline -all -not -exact [all_inputs] [get_ports clk]]
set data_inputs [lsearch -inline -all -not -exact $data_inputs [get_ports rst_n]]
set_input_delay 0 -clock gemv_clock $data_inputs
set_output_delay 0 -clock gemv_clock [all_outputs]
set_false_path -from [get_ports {clk rst_n}]
if {$use_grt} {
    set_propagated_clock [all_clocks]
    source [file join $platform Nangate45.rc]
    set_wire_rc -signal -layer metal3
    set_wire_rc -clock -layer metal6
    set_global_routing_layer_adjustment metal2-metal10 0.5
    set_routing_layers -signal metal2-metal10 -clock metal6-metal10
    read_guides route.guide
    estimate_parasitics -global_routing
}
report_clock_properties
report_worst_slack -max -digits 6
report_worst_slack -min -digits 6
report_checks -path_delay max -group_path_count 3 -digits 6
report_checks -from [all_registers -output_pins] -to [all_registers -data_pins] -path_delay max -group_path_count 3 -digits 6
report_design_area
if {[info exists ::env(PPA_SAIF)]} {
    read_saif -scope $::env(PPA_TOP) $::env(PPA_SAIF)
    report_activity_annotation -report_unannotated
    report_power -digits 9 -format json
}
exit
