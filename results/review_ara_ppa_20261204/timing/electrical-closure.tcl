
set out [file dirname [file normalize [info script]]]
set root [file normalize [file join $out ../../..]]
set previous [file join $root results review_followup_20261203]
set platform [file join $root .. software openroad_src test Nangate45]
set local [file join $out local]
source [file join $previous physical timing-guards.tcl]

proc load_checkpoint {odb platform} {
    set_thread_count 8
    sta::set_thread_count 1
    read_liberty [file join $platform Nangate45_typ.lib]
    read_db $odb
}
proc bind_clock {root period} {
    set ::env(PPA_CLOCK_PERIOD_NS) $period
    read_sdc [file join $root openroad nangate45 constraint.sdc]
    set_propagated_clock [all_clocks]
}
proc routing_policy {platform} {
    source [file join $platform Nangate45.rc]
    set_wire_rc -signal -layer metal3
    set_wire_rc -clock -layer metal6
    set_dont_use {CLKBUF_* AOI211_X1 OAI211_X1}
    set_global_routing_layer_adjustment metal2-metal10 0.5
    set_routing_layers -signal metal2-metal10 -clock metal6-metal10
}
proc report_electrical {label} {
    puts "DFPVU_ELECTRICAL_BEGIN stage=$label"
    report_check_types -max_slew -max_capacitance -max_fanout -violators -digits 6
    puts "DFPVU_ELECTRICAL_END stage=$label"
}
proc report_timing_point {root period} {
    bind_clock $root $period
    assert_timing_boundary
    puts "DFPVU_EXTRACT_TIMING period_ns=$period"
    report_clock_properties
    report_worst_slack -min -digits 6
    report_worst_slack -max -digits 6
    report_tns -min -digits 6
    report_tns -max -digits 6
    report_clock_min_period
    if {$period == 45} {
        report_checks -path_delay min_max -format full_clock_expanded \
            -group_path_count 1 -fields {input_pin slew capacitance fanout} -digits 6
    }
}

set mode $::env(DFPVU_TIMING_MODE)
set tag $::env(DFPVU_TIMING_TAG)
set stem [file join $local $tag]
switch -- $mode {
    repair {
        load_checkpoint $::env(DFPVU_TIMING_INPUT_DB) $platform
        if {![design_is_routed]} {error "repair input contains unrouted signals"}
        routing_policy $platform
        bind_clock $root 45
        read_spef $::env(DFPVU_TIMING_INPUT_SPEF)
        assert_timing_boundary
        report_electrical repair-input-extracted
        # STA starts from the SPEF. As edits invalidate parasitics, OpenROAD
        # uses a placement Steiner tree for touched nets. The detailed-mode
        # tree builder encounters a disconnected grid path on this checkpoint.
        est::set_parasitics_src placement
        puts "DFPVU_REPAIR_BEGIN cap_margin=$::env(DFPVU_CAP_MARGIN) slew_margin=$::env(DFPVU_SLEW_MARGIN)"
        global_route -start_incremental
        repair_design -cap_margin $::env(DFPVU_CAP_MARGIN) -slew_margin $::env(DFPVU_SLEW_MARGIN)
        detailed_placement
        check_placement -verbose
        global_route -end_incremental
        write_db ${stem}-grt.odb
        puts "DFPVU_REPAIR_DONE"
    }
    route {
        load_checkpoint $::env(DFPVU_TIMING_INPUT_DB) $platform
        bind_clock $root 45
        routing_policy $platform
        detailed_route -droute_end_iter $::env(DFPVU_ROUTE_ITERS) -output_drc [file join $out "$tag-drc.rpt"]
        puts "DFPVU_ROUTE_DRVS [detailed_route_num_drvs]"
        puts "DFPVU_ROUTE_CONNECTED [design_is_routed]"
        check_antennas
        puts "DFPVU_ROUTE_ANTENNAS [ant::antenna_violation_count]"
        report_design_area
        write_db ${stem}.odb
    }
    extract {
        load_checkpoint $::env(DFPVU_TIMING_INPUT_DB) $platform
        if {![design_is_routed]} {error "extraction input contains unrouted signals"}
        define_process_corner -ext_model_index 0 X
        set_extraction_rules_file [file join $platform Nangate45.rcx_rules]
        extract_parasitics
        write_spef ${stem}.spef
        read_spef ${stem}.spef
        foreach period {45 25 22.5 21 20.5 20.25 20.2 20.18 20 7.5} {
            report_timing_point $root $period
        }
        report_electrical extracted-after-sweep
        report_design_area
    }
    default {error "unknown timing mode $mode"}
}
puts "DFPVU_STAGE_COMPLETE mode=$mode tag=$tag"
exit
