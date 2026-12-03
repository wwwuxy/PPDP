# Separate diagnostic: retain CTS before unbounded setup repair, then route it.
# The original repair_timing timeout and all its stage records remain untouched.
set output [file normalize [file join [file dirname [info script]] ..]]
set root [file normalize [file join $output ../..]]
set work [file join $output local/physical]
set platform [file normalize [file join $root ../software/openroad_src/test/Nangate45]]
set stage $::env(DFPVU_SCREEN_STAGE)
set previous [dict get {cts place grt screened-cts route screened-grt} $stage]
set_thread_count 8
sta::set_thread_count 1
read_liberty [file join $platform Nangate45_typ.lib]
read_db [file join $work $previous.odb]
read_sdc [file join $root openroad/nangate45/constraint.sdc]
source [file join $platform Nangate45.rc]
source [file join [file dirname [info script]] timing-guards.tcl]
set_wire_rc -signal -layer metal3
set_wire_rc -clock -layer metal6
set_dont_use {CLKBUF_* AOI211_X1 OAI211_X1}
switch -- $stage {
    cts {
        repair_clock_inverters
        clock_tree_synthesis -root_buf BUF_X4 -buf_list BUF_X4 \
            -sink_clustering_enable -sink_clustering_max_diameter 100
        set_propagated_clock [all_clocks]
        repair_clock_nets
        detailed_placement
        check_placement -verbose
        estimate_parasitics -placement
        puts "DFPVU_SCREENING no_setup_repair=1"
    }
    grt {
        set_propagated_clock [all_clocks]
        set_global_routing_layer_adjustment metal2-metal10 0.5
        set_routing_layers -signal metal2-metal10 -clock metal6-metal10
        global_route -guide_file [file join $work screened-route.guide] -congestion_iterations 100
        estimate_parasitics -global_routing
    }
    route {
        set_propagated_clock [all_clocks]
        detailed_route -bottom_routing_layer metal2 -top_routing_layer metal10 \
            -output_drc [file join $output physical screened-detail-route-drc.rpt]
        puts "DFPVU_DETAIL_ROUTE_DRVS [detailed_route_num_drvs]"
    }
}
write_db [file join $work screened-$stage.odb]
write_sdc -no_timestamp [file join $output physical screened-$stage.sdc]
puts "DFPVU_SCREENED_STAGE $stage"
report_design_area
report_clock_properties
if {$stage ne "route"} {
    assert_timing_boundary
    report_worst_slack -min -digits 6
    report_worst_slack -max -digits 6
    report_tns -digits 6
    report_clock_min_period
    report_checks -path_delay min_max -format full_clock_expanded \
        -group_path_count 3 -fields {input_pin slew capacitance fanout} -digits 6
    report_check_types -max_slew -max_capacitance -max_fanout -violators
}
exit
