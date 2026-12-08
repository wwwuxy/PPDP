set out [file normalize [file dirname [info script]]]
set root [file normalize [file join $out ../../../..]]
set platform [file join $root software/openroad_src/test/Nangate45]
set endpoint $::env(DFPVU_POWER_ENDPOINT)
set stage $::env(DFPVU_POWER_STAGE)
set prior [file join $root DFPVU/results/review_followup_20261203/local addmul-$endpoint]
set work [file join $out local $endpoint]
set mapped [file join $prior BenchAddMul-tied.v]
if {[info exists ::env(DFPVU_POWER_VARIANT)]} {
    set work [file join $out local corrected $endpoint $::env(DFPVU_POWER_VARIANT)]
    set prior $work
    set mapped [file join $work netlist.v]
}
file mkdir $work
set_thread_count 4
sta::set_thread_count 1
read_liberty [file join $platform Nangate45_typ.lib]
if {$stage eq "mapped"} {
    read_lef [file join $platform Nangate45_tech.lef]
    read_lef [file join $platform Nangate45_stdcell.lef]
    read_verilog $mapped
    link_design BenchAddMul
} else {
    if {$stage eq "routed" && [info exists ::env(DFPVU_POWER_WORKLOAD)]} {
        read_db [file join $work routed.odb]
    } else {
        read_db [file join $prior grt.odb]
    }
}

set period 45.0
create_clock -name endpoint_clock -period $period [get_ports clock]
set data_inputs [lsearch -inline -all -not -exact [all_inputs] [get_ports clock]]
set data_inputs [lsearch -inline -all -not -exact $data_inputs [get_ports reset]]
set_input_delay [expr {$period * 0.20}] -clock endpoint_clock $data_inputs
set_output_delay [expr {$period * 0.20}] -clock endpoint_clock [all_outputs]
set_false_path -from [get_ports {clock reset}]
if {$stage ne "mapped"} {
    set_propagated_clock [all_clocks]
    source [file join $platform Nangate45.rc]
    set_wire_rc -signal -layer metal3
    set_wire_rc -clock -layer metal6
    set_global_routing_layer_adjustment metal2-metal10 0.5
    set_routing_layers -signal metal2-metal10 -clock metal6-metal10
    if {$stage eq "grt" && ![info exists ::env(DFPVU_POWER_WORKLOAD)]} {
        write_verilog [file join $work $stage.v]
        exit
    }
    if {$stage eq "grt"} {
        read_guides [file join $prior route.guide]
        estimate_parasitics -global_routing
    } elseif {$stage eq "routed"} {
        set spef [file join $work routed.spef]
        set routed [file join $work routed.odb]
        if {[info exists ::env(DFPVU_POWER_WORKLOAD)]} {
            read_spef $spef
        } else {
            read_guides [file join $prior route.guide]
            foreach net [[ord::get_db_block] getNets] {
                if {[$net getSigType] in {POWER GROUND} && ![$net isSpecial]} {
                    if {[llength [$net getITerms]] || [llength [$net getBTerms]] ||
                        [llength [$net getSWires]] || [$net getWire] ne "NULL"} {
                        error "cannot classify a connected PG net"
                    }
                    $net setSpecial
                }
            }
            detailed_route -droute_end_iter 12 -output_drc [file join $work routed-drc.rpt]
            puts "DFPVU_ROUTE drvs=[detailed_route_num_drvs] routed=[design_is_routed]"
            if {[detailed_route_num_drvs] || ![design_is_routed]} {error "signal routing incomplete"}
            check_antennas
            write_db $routed
            write_verilog [file join $work routed.v]
            define_process_corner -ext_model_index 0 X
            extract_parasitics -ext_model_file [file join $platform Nangate45.rcx_rules]
            write_spef $spef
            exit
        }
    } else {
        error "unknown stage $stage"
    }
}
if {![info exists ::env(DFPVU_POWER_WORKLOAD)]} {
    write_verilog [file join $work $stage.v]
    exit
}
set workload $::env(DFPVU_POWER_WORKLOAD)
read_saif -scope BenchAddMul [file join $work $stage-$workload.saif.gz]
report_clock_properties
report_worst_slack -max -digits 6
report_worst_slack -min -digits 6
report_check_types -max_slew -max_capacitance -max_fanout -violators
report_design_area
report_activity_annotation
report_power -digits 9
report_power -digits 9 -format json
exit
