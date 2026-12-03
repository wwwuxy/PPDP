set output [file normalize [file join [file dirname [info script]] ..]]
set root [file normalize [file join $output ../..]]
set work [file join $output local/physical]
set platform [file normalize [file join $root ../software/openroad_src/test/Nangate45]]
source [file join [file dirname [info script]] timing-guards.tcl]
set_thread_count 8
sta::set_thread_count 1
read_liberty [file join $platform Nangate45_typ.lib]
read_db [file join $work route-resume.odb]
if {![design_is_routed]} {error "unrouted nets in detailed-route database"}
puts "DFPVU_EXTRACT_ROUTING design_is_routed=1"
check_antennas
puts "DFPVU_EXTRACT_ANTENNAS [ant::antenna_violation_count]"

define_process_corner -ext_model_index 0 X
extract_parasitics -ext_model_file [file join $platform Nangate45.rcx_rules]
set spef [file join $work route-resume.spef]
write_spef $spef
read_spef $spef
foreach period {45 20} {
    set ::env(PPA_CLOCK_PERIOD_NS) $period
    read_sdc [file join $root openroad/nangate45/constraint.sdc]
    set_propagated_clock [all_clocks]
    assert_timing_boundary
    puts "DFPVU_EXTRACT_TIMING period_ns=$period"
    report_clock_properties
    report_worst_slack -min -digits 6
    report_worst_slack -max -digits 6
    report_tns -digits 6
    report_clock_min_period
    report_checks -path_delay min_max -format full_clock_expanded \
        -group_path_count 1 -fields {input_pin slew capacitance fanout} -digits 6
    report_check_types -max_slew -max_capacitance -max_fanout -violators
}
exit
