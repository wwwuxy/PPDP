set out [file dirname [file normalize [info script]]]
set root [file normalize [file join $out ../../..]]
set prior [file join $root results review_followup_20261203 local physical]
set platform [file join $root .. software openroad_src test Nangate45]
set local [file join $out local]
set_thread_count 8
sta::set_thread_count 1
read_liberty [file join $platform Nangate45_typ.lib]
read_db [file join $prior route-resume.odb]
set ::env(PPA_CLOCK_PERIOD_NS) 45
read_sdc [file join $root openroad nangate45 constraint.sdc]
set_propagated_clock [all_clocks]
set block [ord::get_db_block]
set pins_file [open [file join $out targeted-driver-pins.txt] r]
set resized 0
set buffered 0
set counts {}

while {[gets $pins_file path] >= 0} {
    lassign [split $path /] name pin
    set inst [$block findInst $name]
    if {$inst eq "NULL"} { error "missing driver $path" }
    set terminal [$inst findITerm $pin]
    if {$terminal eq "NULL" || [$terminal getIoType] ne "OUTPUT"} {
        error "unsupported driver $path"
    }
    set master [[$inst getMaster] getName]
    if {![regexp {^(.+)_X([0-9]+)$} $master -> family drive]} {
        error "unknown Nangate drive strength for $master"
    }
    set replacement {}
    foreach strength {2 4 8 16 32} {
        if {$strength <= $drive} { continue }
        set candidate [get_lib_cells -quiet */${family}_X${strength}]
        if {[llength $candidate] == 1} {
            set replacement $candidate
            break
        }
    }
    if {[llength $replacement] != 0} {
        replace_cell [get_cells $name] $replacement
        puts "DFPVU_RESIZE pin=$path from=$master to=[get_full_name [lindex $replacement 0]]"
        incr resized
    } else {
        set net [$terminal getNet]
        if {$net eq "NULL"} { error "missing net on $path" }
        insert_buffer -net [$net getName] -buffer_cell BUF_X8 \
            -buffer_name extracted_cap_buf -net_name extracted_cap_net
        puts "DFPVU_BUFFER pin=$path cell=BUF_X8 driver=$master"
        incr buffered
    }
}
close $pins_file
puts "DFPVU_TARGET_EDITS resized=$resized buffered=$buffered"
if {$resized + $buffered != 602} { error "electrical repair list incomplete" }
detailed_placement
check_placement -verbose

# Regenerate all signal routes and guides from the legalized edited netlist.
# The baseline PG placeholder and special wires are left untouched.
set cleared 0
foreach net [$block getNets] {
    if {[$net isSpecial] || [$net getSigType] in {POWER GROUND}} { continue }
    set wire [$net getWire]
    if {$wire ne "NULL"} {
        odb::dbWire_destroy $wire
        incr cleared
    }
    $net clearGuides
}
puts "DFPVU_TARGET_REROUTE cleared_signal_wires=$cleared"
set_global_routing_layer_adjustment metal2-metal10 0.5
set_routing_layers -signal metal2-metal10 -clock metal6-metal10
global_route -guide_file [file join $local targeted.guide] -congestion_iterations 100
write_db [file join $local targeted-grt.odb]
puts "DFPVU_TARGET_COMPLETE"
exit
