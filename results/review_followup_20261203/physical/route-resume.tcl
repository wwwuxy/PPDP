# The frozen GRT has a zero_ GROUND placeholder with no connected pins.
# Classify only verified-empty PG placeholders as special; route all signals.
set output [file normalize [file join [file dirname [info script]] ..]]
set root [file normalize [file join $output ../..]]
set work [file join $output local/physical]
set platform [file normalize [file join $root ../software/openroad_src/test/Nangate45]]
set_thread_count 8
sta::set_thread_count 1
read_liberty [file join $platform Nangate45_typ.lib]
read_db [file join $work route-repair.odb]
read_sdc [file join $root openroad/nangate45/constraint.sdc]
set_propagated_clock [all_clocks]
set changed 0
foreach net [[ord::get_db_block] getNets] {
    if {[$net getSigType] in {POWER GROUND} && ![$net isSpecial]} {
        if {[llength [$net getITerms]] != 0 || [llength [$net getBTerms]] != 0 ||
            [llength [$net getSWires]] != 0 || [$net getWire] ne "NULL"} {
            error "connected PG net requires a real power-routing flow: [$net getName]"
        }
        puts "DFPVU_EMPTY_PG name=[$net getName] pins=0 wires=0 special=1"
        $net setSpecial
        incr changed
    }
}
puts "DFPVU_EMPTY_PG_RECLASSIFIED $changed"
set_routing_layers -signal metal2-metal10 -clock metal6-metal10
detailed_route -droute_end_iter 15 -output_drc [file join $output physical detailed-route-resume-drc.rpt]
puts "DFPVU_DETAIL_ROUTE_DRVS [detailed_route_num_drvs]"
write_db [file join $work route-resume.odb]
report_design_area
puts "DFPVU_ROUTE_SCOPE signal_routing_only extracted_rc=0 setup_repair=0"
exit
