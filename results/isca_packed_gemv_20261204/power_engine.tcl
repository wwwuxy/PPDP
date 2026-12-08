set platform $::env(PPA_PLATFORM)
set_thread_count 4
sta::set_thread_count 1
read_liberty [file join $platform Nangate45_typ.lib]
read_db routed.odb
read_spef routed.spef
create_clock -name gemv_clock -period 20 [get_ports clk]
set_propagated_clock [all_clocks]
read_saif -scope packed_gemv $::env(PPA_SAIF)
report_activity_annotation -report_unannotated
report_power -digits 9 -format json
exit
