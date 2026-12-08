set out [file dirname [file normalize [info script]]]
set root [file normalize [file join $out ../../..]]
set platform [file join $root .. software openroad_src test Nangate45]
set base [file join $out local]
set_thread_count 8
sta::set_thread_count 1
read_liberty [file join $platform Nangate45_typ.lib]
read_db [file join $base pass2-grt.odb]
set ::env(PPA_CLOCK_PERIOD_NS) 45
read_sdc [file join $root openroad nangate45 constraint.sdc]
set_propagated_clock [all_clocks]
set_global_routing_layer_adjustment metal2-metal10 0.5
set_routing_layers -signal metal2-metal10 -clock metal6-metal10
set rerouted 0
set retained 0
foreach net [[ord::get_db_block] getNets] {
    if {[$net isSpecial]} { continue }
    if {[$net getWire] eq "NULL"} {
        $net clearGuides
        incr rerouted
    } else {
        incr retained
    }
}
puts "DFPVU_REFRESH_GUIDES candidate_nets=$rerouted retained_wires=$retained"
global_route -guide_file [file join $base refreshed.guide] -congestion_iterations 100
write_db [file join $base pass2-refreshed-grt.odb]
puts "DFPVU_REFRESH_COMPLETE"
exit
