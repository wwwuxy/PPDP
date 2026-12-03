# Flow validation fixture, not a functional hardware test.
set root [file normalize [file join [file dirname [info script]] ../../..]]
read_liberty [file join $root ../software/openroad_src/test/Nangate45/Nangate45_typ.lib]
read_lef [file join $root ../software/openroad_src/test/Nangate45/Nangate45_tech.lef]
read_lef [file join $root ../software/openroad_src/test/Nangate45/Nangate45_stdcell.lef]
read_verilog [file join [file dirname [info script]] timing-guard-fixture.v]
set kind $::env(DFPVU_GUARD_CASE)
if {$kind eq "no_reg_path"} {link_design guard_no_path} else {link_design guard_top}
if {$kind eq "virtual" || $kind eq "legacy_virtual"} {
    create_clock -name dfpvu_vclk -period 45
} else {
    create_clock -name dfpvu_vclk -period 45 [get_ports clock]
}
set_input_delay 1 -clock dfpvu_vclk [get_ports data]
if {$kind ne "unconstrained"} {set_output_delay 1 -clock dfpvu_vclk [get_ports result]}
if {$kind eq "legacy_virtual"} {
    # This reproduces the original bug: warnings with a successful process exit.
    check_setup -no_clock -unconstrained_endpoints -loops -verbose
    puts "LEGACY_BAD_BOUNDARY_RETURNED_SUCCESS"
} else {
    source [file join [file dirname [info script]] timing-guards.tcl]
    assert_timing_boundary
}
exit
