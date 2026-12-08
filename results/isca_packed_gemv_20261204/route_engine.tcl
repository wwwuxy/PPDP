set platform $::env(PPA_PLATFORM)
set period $::env(PPA_PERIOD)
set_thread_count 8
sta::set_thread_count 1
read_liberty [file join $platform Nangate45_typ.lib]
read_db grt.odb
create_clock -name gemv_clock -period $period [get_ports clk]
set data_inputs [lsearch -inline -all -not -exact [all_inputs] [get_ports clk]]
set data_inputs [lsearch -inline -all -not -exact $data_inputs [get_ports rst_n]]
set_input_delay 0 -clock gemv_clock $data_inputs
set_output_delay 0 -clock gemv_clock [all_outputs]
set_false_path -from [get_ports {clk rst_n}]
set_propagated_clock [all_clocks]
set_routing_layers -signal metal2-metal10 -clock metal6-metal10
foreach net [[ord::get_db_block] getNets] {
    if {[$net getSigType] in {POWER GROUND} && ![$net isSpecial]} {
        if {[llength [$net getITerms]] || [llength [$net getBTerms]] ||
            [llength [$net getSWires]] || [$net getWire] ne "NULL"} {
            error "connected power net requires an explicit power network"
        }
        $net setSpecial
    }
}
detailed_route -droute_end_iter 9 -output_drc routed-drc.rpt
puts "PACKED_ENGINE_ROUTE drc=[detailed_route_num_drvs] connected=[design_is_routed]"
write_db routed.odb
if {![design_is_routed]} {exit}
check_antennas
puts "PACKED_ENGINE_ANTENNA [ant::antenna_violation_count]"
define_process_corner -ext_model_index 0 X
extract_parasitics -ext_model_file [file join $platform Nangate45.rcx_rules]
write_spef routed.spef
read_spef routed.spef
report_clock_properties
report_worst_slack -max -digits 6
report_worst_slack -min -digits 6
report_check_types -max_slew -max_capacitance -max_fanout -violators
report_design_area
write_verilog routed.v
exit
