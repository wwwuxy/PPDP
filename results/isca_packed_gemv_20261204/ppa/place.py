#!/usr/bin/env python3
"""Place each mapped endpoint, synthesize its clock tree, and estimate wire RC."""
import argparse
import os
import shutil

from map import HERE, LIBERTY, OPENROAD, PERIOD_NS, PLATFORM, VARIANTS, YOSYS, run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('variant', choices=VARIANTS)
    parser.add_argument('--hold-repair', action='store_true')
    args = parser.parse_args()
    mapped = HERE / 'local' / args.variant
    base = HERE / 'local' / 'hold' / args.variant if args.hold_repair else mapped
    if args.hold_repair:
        base.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(mapped / 'netlist.v', base / 'netlist.v')
    top = 'posit_exchange' if args.variant == 'exchange' else 'ordered_mac'
    env = dict(os.environ, PPA_TOP=top, PPA_PLATFORM=str(PLATFORM), PPA_PERIOD=str(PERIOD_NS))
    if args.hold_repair:
        env['PPA_HOLD_REPAIR'] = '1'
    run([OPENROAD, '-no_init', '-exit', HERE / 'place.tcl'], base, base / 'place.log', 480, env)
    link = (f'read_liberty -lib {LIBERTY}; read_verilog grt.v; '
            f'hierarchy -check -top {top}; write_json grt.json')
    run([YOSYS, '-Q', '-T', '-p', link], base, base / 'grt-link.log', 120)


if __name__ == '__main__':
    main()
