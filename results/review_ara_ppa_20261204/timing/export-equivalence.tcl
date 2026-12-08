set out [file dirname [file normalize [info script]]]
set root [file normalize [file join $out ../../..]]
set prior [file join $root results review_followup_20261203 local physical]
set platform [file join $root .. software openroad_src test Nangate45]
set local [file join $out local]
read_liberty [file join $platform Nangate45_typ.lib]
set which $::env(DFPVU_EQUIVALENCE_DESIGN)
set checkpoint [dict get [dict create base [file join $prior route-resume.odb] \
                                     targeted [file join $local targeted-grt.odb]] $which]
read_db $checkpoint
write_verilog [file join $local "$which-gates.v"]
puts "DFPVU_GATES_EXPORTED $which"
exit
