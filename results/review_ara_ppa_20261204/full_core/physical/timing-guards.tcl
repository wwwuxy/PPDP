proc assert_timing_boundary {} {
    set ports [get_ports -quiet clock]
    if {[llength $ports] != 1} {error "expected one real top clock port"}
    set clocks [get_clocks -quiet ppdp_vclk]
    if {[llength $clocks] == 0} {set clocks [get_clocks -quiet dfpvu_vclk]}
    if {[llength $clocks] != 1} {error "missing the PPDP design clock"}
    set sources [[lindex $clocks 0] sources]
    if {[llength $sources] != 1 ||
        [get_full_name [lindex $sources 0]] ne [get_full_name [lindex $ports 0]]} {
        error "the PPDP design clock must bind to the real clock port"
    }
    set registers [all_registers -clock_pins]
    if {[llength $registers] == 0} {error "no sequential clock sinks"}
    if {![check_setup -no_clock -unconstrained_endpoints -loops -verbose]} {
        error "fatal timing-constraint sanity failure"
    }
    set paths [find_timing_paths -from $registers -to [all_registers -data_pins] \
        -path_delay max -group_path_count 1]
    if {[llength $paths] == 0} {error "no register-to-register timing paths"}
    puts "DFPVU_TIMING_BOUNDARY real_clock=1 sinks=[llength $registers] reg_paths=[llength $paths]"
}
