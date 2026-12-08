# Standalone Nangate45 diagnostic flow, based on the local OpenROAD test flow.
# Stage checkpoints are retained; a later failure never promotes an earlier one.
set output [file normalize [file join [file dirname [info script]] ..]]
set root [file normalize [file join $output ../../..]]
set work [file join $output local/physical]
set platform [file normalize [file join $root ../software/openroad_src/test/Nangate45]]
set stage $::env(DFPVU_PHYSICAL_STAGE)
source [file join [file dirname [info script]] timing-guards.tcl]
set_thread_count 8
sta::set_thread_count 1
read_liberty [file join $platform Nangate45_typ.lib]
if {$stage eq "floorplan"} {
    read_lef [file join $platform Nangate45_tech.lef]
    read_lef [file join $platform Nangate45_stdcell.lef]
    read_verilog [file join $work PvuTop-mapped.v]
    link_design PvuTop
} else {
    set previous [dict get {place floorplan cts place grt cts route grt} $stage]
    read_db [file join $work $previous.odb]
}
read_sdc [file join $root openroad/nangate45/constraint.sdc]
source [file join $platform Nangate45.rc]
set_wire_rc -signal -layer metal3
set_wire_rc -clock -layer metal6
set_dont_use {CLKBUF_* AOI211_X1 OAI211_X1}

switch -- $stage {
    floorplan {
        initialize_floorplan -site FreePDK45_38x28_10R_NP_162NW_34O \
            -utilization 40 -aspect_ratio 1 -core_space 10
        source [file join $platform Nangate45.tracks]
        place_pins -hor_layers metal3 -ver_layers metal2
    }
    place {
        remove_buffers
        global_placement -density 0.50 -pad_left 1 -pad_right 1
        estimate_parasitics -placement
        repair_design -slew_margin 10 -cap_margin 10
        repair_tie_fanout -separation 5 LOGIC0_X1/Z
        repair_tie_fanout -separation 5 LOGIC1_X1/Z
        detailed_placement
        check_placement -verbose
        estimate_parasitics -placement
    }
    cts {
        repair_clock_inverters
        clock_tree_synthesis -root_buf BUF_X4 -buf_list BUF_X4 \
            -sink_clustering_enable -sink_clustering_max_diameter 100
        set_propagated_clock [all_clocks]
        repair_clock_nets
        detailed_placement
        estimate_parasitics -placement
        # Bounded screening: retain CTS without setup optimization.
        detailed_placement
        check_placement -verbose
        estimate_parasitics -placement
    }
    grt {
        set_propagated_clock [all_clocks]
        set_global_routing_layer_adjustment metal2-metal10 0.5
        set_routing_layers -signal metal2-metal10 -clock metal6-metal10
        global_route -guide_file [file join $work route.guide] -congestion_iterations 100
        estimate_parasitics -global_routing
    }
    route {
        set_propagated_clock [all_clocks]
        set_routing_layers -signal metal2-metal10 -clock metal6-metal10
        detailed_route \
            -output_drc [file join $output physical detailed-route-drc.rpt]
        puts "DFPVU_DETAIL_ROUTE_DRVS [detailed_route_num_drvs]"
        # No extracted RC or signoff frequency is claimed at this stage.
    }
    default {error "unsupported diagnostic stage $stage"}
}
write_db [file join $work $stage.odb]
write_verilog [file join $work $stage.v]
write_sdc -no_timestamp [file join $output physical $stage.sdc]
puts "DFPVU_STAGE $stage"
report_design_area
report_clock_properties
if {$stage ne "floorplan" && $stage ne "route"} {
    if {$stage eq "cts" || $stage eq "grt"} {set_propagated_clock [all_clocks]}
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
