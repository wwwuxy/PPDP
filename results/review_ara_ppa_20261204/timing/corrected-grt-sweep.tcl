set out [file dirname [file normalize [info script]]]
set root [file normalize [file join $out ../../..]]
set previous [file join $root results review_followup_20261203]
set platform [file join $root .. software openroad_src test Nangate45]
source [file join $previous physical timing-guards.tcl]

set_thread_count 8
sta::set_thread_count 1
read_liberty [file join $platform Nangate45_typ.lib]
read_db $::env(DFPVU_CORRECTED_GRT_DB)
set ::env(PPA_CLOCK_PERIOD_NS) 45
read_sdc [file join $root openroad nangate45 constraint.sdc]
set_propagated_clock [all_clocks]
source [file join $platform Nangate45.rc]
set_wire_rc -signal -layer metal3
set_wire_rc -clock -layer metal6
estimate_parasitics -global_routing
foreach period {45 25 22.5 21 20.5 20.25 20.2 20.18 20 7.5} {
    set ::env(PPA_CLOCK_PERIOD_NS) $period
    read_sdc [file join $root openroad nangate45 constraint.sdc]
    set_propagated_clock [all_clocks]
    assert_timing_boundary
    puts "DFPVU_GRT_TIMING period_ns=$period"
    report_worst_slack -min -digits 6
    report_worst_slack -max -digits 6
    report_tns -min -digits 6
    report_tns -max -digits 6
    report_clock_min_period
}
puts "DFPVU_ELECTRICAL_BEGIN stage=grt-estimated"
report_check_types -max_slew -max_capacitance -max_fanout -violators -digits 6
puts "DFPVU_ELECTRICAL_END stage=grt-estimated"
report_design_area
puts "DFPVU_STAGE_COMPLETE mode=grt-sweep tag=corrected"
exit
