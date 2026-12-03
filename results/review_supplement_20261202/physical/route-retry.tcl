# Retry only the command-interface failure; GRT input remains frozen.
set output [file normalize [file join [file dirname [info script]] ..]]
set root [file normalize [file join $output ../..]]
set work [file join $output local/physical]
set platform [file normalize [file join $root ../software/openroad_src/test/Nangate45]]
set_thread_count 8
sta::set_thread_count 1
read_liberty [file join $platform Nangate45_typ.lib]
read_db [file join $work screened-grt.odb]
read_sdc [file join $root openroad/nangate45/constraint.sdc]
set_propagated_clock [all_clocks]
# Current local OpenROAD rejects detailed_route's former bottom/top flags.
set_routing_layers -signal metal2-metal10 -clock metal6-metal10
detailed_route -output_drc [file join $output physical detail-route-v2-drc.rpt]
puts "DFPVU_DETAIL_ROUTE_DRVS [detailed_route_num_drvs]"
write_db [file join $work screened-route-v2.odb]
write_sdc -no_timestamp [file join $output physical screened-route-v2.sdc]
report_design_area
puts "DFPVU_ROUTE_SCOPE signal_routing_only extracted_rc=0 setup_repair=0"
exit
