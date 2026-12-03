# Fixed-netlist constraint sweep; it does not re-optimize for each target.
set output [file normalize [file join [file dirname [info script]] ..]]
set root [file normalize [file join $output ../..]]
set work [file join $output local/physical]
set platform [file normalize [file join $root ../software/openroad_src/test/Nangate45]]
set stage $::env(DFPVU_PHYSICAL_STAGE)
source [file join [file dirname [info script]] timing-guards.tcl]
set_thread_count 8
sta::set_thread_count 1
read_liberty [file join $platform Nangate45_typ.lib]
if {$stage eq "mapped"} {
    read_lef [file join $platform Nangate45_tech.lef]
    read_lef [file join $platform Nangate45_stdcell.lef]
    read_verilog [file join $work PvuTop-mapped.v]
    link_design PvuTop
} else {
    read_db [file join $work $stage.odb]
    source [file join $platform Nangate45.rc]
    set_wire_rc -signal -layer metal3
    set_wire_rc -clock -layer metal6
}
foreach period {7.5 20 45 60 100} {
    set ::env(PPA_CLOCK_PERIOD_NS) $period
    read_sdc [file join $root openroad/nangate45/constraint.sdc]
    if {$stage eq "cts" || $stage eq "grt"} {set_propagated_clock [all_clocks]}
    if {$stage eq "grt"} {
        estimate_parasitics -global_routing
    } elseif {$stage ne "mapped"} {
        estimate_parasitics -placement
    }
    puts "DFPVU_SWEEP stage=$stage period_ns=$period"
    report_clock_properties
    assert_timing_boundary
    report_worst_slack -min -digits 6
    report_worst_slack -max -digits 6
    report_tns -digits 6
    report_clock_min_period
    report_checks -path_delay min_max -format full_clock_expanded \
        -group_path_count 1 -fields {input_pin slew capacitance fanout} -digits 6
}
exit
