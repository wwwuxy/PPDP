set platform $::env(PPA_PLATFORM)
set_thread_count 4
sta::set_thread_count 1
read_liberty [file join $platform Nangate45_typ.lib]
read_db grt.odb
create_clock -name gemv_clock -period 20 [get_ports clk]
set_propagated_clock [all_clocks]
source [file join $platform Nangate45.rc]
set_wire_rc -signal -layer metal3
set_wire_rc -clock -layer metal6
estimate_parasitics -placement
read_saif -scope packed_gemv $::env(PPA_SAIF)
report_activity_annotation -report_unannotated
report_power -digits 9 -format json
exit
