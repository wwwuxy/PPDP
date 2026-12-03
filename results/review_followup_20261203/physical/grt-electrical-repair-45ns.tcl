set output [file normalize [file join [file dirname [info script]] ..]]
set root [file normalize [file join $output ../..]]
set work [file join $output local/physical]
set platform [file normalize [file join $root ../software/openroad_src/test/Nangate45]]
source [file join [file dirname [info script]] timing-guards.tcl]
set_thread_count 8
sta::set_thread_count 1
read_liberty [file join $platform Nangate45_typ.lib]
read_db [file join $work grt.odb]
read_sdc [file join $root openroad/nangate45/constraint.sdc]
source [file join $platform Nangate45.rc]
set_wire_rc -signal -layer metal3
set_wire_rc -clock -layer metal6
set_dont_use {CLKBUF_* AOI211_X1 OAI211_X1}
set_global_routing_layer_adjustment metal2-metal10 0.5
set_routing_layers -signal metal2-metal10 -clock metal6-metal10
set_propagated_clock [all_clocks]
estimate_parasitics -global_routing
assert_timing_boundary
puts "DFPVU_ELECTRICAL_CHECK baseline"
report_check_types -max_slew -max_capacitance -max_fanout -violators

global_route -start_incremental
repair_design -cap_margin 15 -slew_margin 10
detailed_placement
check_placement -verbose
global_route -end_incremental
estimate_parasitics -global_routing
assert_timing_boundary
puts "DFPVU_ELECTRICAL_CHECK repaired"
report_worst_slack -min -digits 6
report_worst_slack -max -digits 6
report_clock_min_period
report_check_types -max_slew -max_capacitance -max_fanout -violators
report_design_area
write_db [file join $work grt-electrical-repair-45ns.odb]
exit
