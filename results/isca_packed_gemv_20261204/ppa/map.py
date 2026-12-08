#!/usr/bin/env python3
"""Map the matched four-term ordered MAC and IEEE exchange to the same library."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parent))
from build import ROOT, BASE, CELLS, DEPENDENCIES

REVIEW = HERE.parents[1] / 'review_ara_ppa_20261204/area_power'
PLATFORM = ROOT / 'software/openroad_src/test/Nangate45'
LIBERTY = PLATFORM / 'Nangate45_typ.lib'
YOSYS = BASE / 'yosys-plugin-enabled/yosys'
SLANG = REVIEW / 'local/slang-corrected/slang.so'
OPENROAD = ROOT / 'software/bin/openroad'
VARIANTS = ('posit', 'ieee', 'exchange')
PERIOD_NS = 20


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def run(command, work, log, timeout, env=None):
    with log.open('w') as output:
        subprocess.run(command, cwd=work, stdout=output, stderr=subprocess.STDOUT,
                       check=True, timeout=timeout, env=env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('variant', choices=VARIANTS)
    parser.add_argument('--reuse-mapping', action='store_true',
                        help='regenerate linkable gate data from an existing mapped Verilog')
    args = parser.parse_args()
    work = HERE / 'local' / args.variant
    work.mkdir(parents=True, exist_ok=True)
    top = 'posit_exchange' if args.variant == 'exchange' else 'ordered_mac'
    params = '' if args.variant == 'exchange' else f'-G Posit={int(args.variant == "posit")}'
    sources = {'ieee': DEPENDENCIES[:-1], 'posit': [DEPENDENCIES[2], DEPENDENCIES[-1]],
               'exchange': [DEPENDENCIES[-1]]}
    rtl = HERE / 'frozen/ordered_mac.sv' if top == 'ordered_mac' else HERE.parent / f'{top}.sv'
    inputs = [*sources[args.variant], rtl]
    assert sha(DEPENDENCIES[-1]) == 'c755cedbf8187bf7a65b064b3723283c014540c88dd9caca553501a0e3d483d6'
    script = work / 'map.ys'
    script.write_text('\n'.join([
        f'read_slang --ignore-assertions --top {top} {params} -I{CELLS}/include ' + ' '.join(map(str, inputs)),
        f'hierarchy -check -top {top}', f'synth -top {top} -flatten -noabc -noshare',
        f'dfflibmap -liberty {LIBERTY}', f'read_liberty -lib {LIBERTY}',
        f'abc -fast -liberty {LIBERTY} -D {1000 * PERIOD_NS}', 'clean', 'check -mapped -assert',
        'hilomap -singleton -hicell LOGIC1_X1 Z -locell LOGIC0_X1 Z', 'check -mapped -assert',
        f'tee -o stat.json stat -json -liberty {LIBERTY}',
        'write_verilog -noattr -noexpr netlist.v',
    ]) + '\n')
    command = [YOSYS, '-m', SLANG, '-Q', '-T', '-s', script]
    if not args.reuse_mapping:
        run(command, work, work / 'map.log', 360)
    link = (f'read_liberty -lib {LIBERTY}; read_verilog netlist.v; '
            f'hierarchy -check -top {top}; write_json netlist.json')
    run([YOSYS, '-Q', '-T', '-p', link], work, work / 'link.log', 120)
    timing = HERE / 'timing.tcl'
    env = dict(os.environ, PPA_TOP=top, PPA_PLATFORM=str(PLATFORM), PPA_PERIOD=str(PERIOD_NS))
    run([OPENROAD, '-no_init', '-exit', timing], work, work / 'timing.log', 120, env)
    stats = json.loads((work / 'stat.json').read_text())['design']
    manifest = {'variant': args.variant, 'top': top, 'period_ns': PERIOD_NS, 'area_um2': stats['area'],
                'cells': stats['num_cells_by_type'],
                'sha256': {str(path.relative_to(ROOT)): sha(path) for path in
                           [*inputs, script, timing, LIBERTY, YOSYS, SLANG, OPENROAD, work / 'netlist.json', work / 'netlist.v']}}
    (HERE / f'{args.variant}-map.json').write_text(json.dumps(manifest, indent=2) + '\n')


if __name__ == '__main__':
    main()
