set out [file dirname [file normalize [info script]]]
set root [file normalize [file join $out ../../..]]
set previous [file join $root results review_followup_20261203]
set platform [file join $root .. software openroad_src test Nangate45]
set local [file join $out local]
source [file join $previous physical timing-guards.tcl]

set_thread_count 14
sta::set_thread_count 1
read_liberty [file join $platform Nangate45_typ.lib]
read_db $::env(DFPVU_CORRECTED_GRT_DB)
set ::env(PPA_CLOCK_PERIOD_NS) 45
read_sdc [file join $root openroad nangate45 constraint.sdc]
set_propagated_clock [all_clocks]
assert_timing_boundary

# Preserve a connected supply net, and classify only an unused PG placeholder.
set classified 0
foreach net [[ord::get_db_block] getNets] {
    if {[$net getSigType] in {POWER GROUND} && ![$net isSpecial]} {
        if {[llength [$net getITerms]] != 0 || [llength [$net getBTerms]] != 0 ||
            [llength [$net getSWires]] != 0 || [$net getWire] ne "NULL"} {
            error "connected PG net requires a real power-routing flow: [$net getName]"
        }
        puts "DFPVU_UNUSED_PG_PLACEHOLDER name=[$net getName]"
        $net setSpecial
        incr classified
    }
}
puts "DFPVU_UNUSED_PG_CLASSIFIED $classified"
set_routing_layers -signal metal2-metal10 -clock metal6-metal10
detailed_route -droute_end_iter $::env(DFPVU_CORRECTED_ROUTE_ITERS) \
    -output_drc [file join $local corrected-drc.rpt] -drc_report_iter_step 1
puts "DFPVU_ROUTE_DRVS [detailed_route_num_drvs]"
puts "DFPVU_ROUTE_CONNECTED [design_is_routed]"
check_antennas
puts "DFPVU_ROUTE_ANTENNAS [ant::antenna_violation_count]"
report_design_area
write_db [file join $local corrected.odb]
puts "DFPVU_STAGE_COMPLETE mode=route tag=corrected"
exit
