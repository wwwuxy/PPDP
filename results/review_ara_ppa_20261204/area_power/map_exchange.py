#!/usr/bin/env python3
"""Remap and exercise both arms of the four-lane IEEE exchange ablation."""

import argparse
import json
import struct
import subprocess

from activity import HERE, ROOT, INPUTS, PLATFORM, circuit_description, read_workload, sha256
from map_controls import TOOL


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('variant', choices=('raw-p32', 'with-exchange'))
    variant = parser.parse_args().variant
    work = HERE / 'local/corrected/exchange' / variant
    work.mkdir(parents=True, exist_ok=True)
    prefix = HERE / f'corrected-exchange-{variant}'
    ref = HERE.parents[1] / 'review_system_20261203/exchange_cost'
    source = HERE.parents[1] / 'review_followup_20261203/local/division-sticky/vsrc/PvuTop.sv'
    wrapper = ref / f'{variant}.sv'
    liberty = PLATFORM / 'Nangate45_typ.lib'
    yosys = TOOL / 'yosys-plugin-enabled/yosys'
    slang = HERE / 'local/slang-corrected/slang.so'
    script = prefix.with_suffix('.ys')
    stat = prefix.with_suffix('.stat.json')
    script.write_text('\n'.join([
        f'read_slang --top ExchangeCost {source} {wrapper}',
        'hierarchy -check -top ExchangeCost',
        'synth -top ExchangeCost -flatten -noabc -noshare',
        f'dfflibmap -liberty {liberty}', f'read_liberty -lib {liberty}',
        f'abc -fast -liberty {liberty} -D 45000', 'clean', 'check -mapped -assert',
        f'tee -o {stat} stat -json -liberty {liberty}',
        'hilomap -singleton -hicell LOGIC1_X1 Z -locell LOGIC0_X1 Z',
        'check -mapped -assert', f'write_json {work / "netlist.json"}',
    ]) + '\n')
    command = [str(yosys), '-m', str(slang), '-Q', '-T', '-s', str(script)]
    log = work / 'map.log'
    with log.open('w') as output:
        subprocess.run(command, cwd=work, stdout=output, stderr=subprocess.STDOUT,
                       check=True, timeout=240)

    module = json.loads((work / 'netlist.json').read_text())['modules']['ExchangeCost']
    circuit = work / 'netlist.circuit'
    circuit_description(module, circuit)
    tests = {'exact-add': work / 'exact-add.vectors', 'exact-mul': work / 'exact-mul.vectors'}
    inputs = {test: read_workload(test, 'dfpvu', path) for test, path in tests.items()}
    if variant == 'with-exchange':
        trace = work / 'convert-both-ways.vectors'
        tests['convert-both-ways'] = trace
        oracle = INPUTS / 'exact-op1-43525531.bin'
        inputs['convert-both-ways'] = {str(oracle.relative_to(ROOT)): sha256(oracle)}
        with trace.open('w') as output:
            for row in struct.iter_unpack('<28I', oracle.read_bytes()):
                if row[3] != 4:
                    raise ValueError('expected a four-lane exchange workload')
                for opcode, encoded, golden in ((7, row[4:8], row[12:16]), (8, row[12:16], row[4:8])):
                    words = (opcode, *encoded, 0, 0, 0, 0, *golden)
                    print(' '.join(f'{word:x}' for word in words), file=output)

    checked = {}
    for test, path in tests.items():
        result = subprocess.run([HERE / 'local/simulate', circuit, path, work / f'{test}.activity',
                                 'zero'], check=True, stdout=subprocess.PIPE, text=True)
        checked[test] = json.loads(result.stdout)
    manifest = {'command': command, 'exit_code': 0, 'log_sha256': sha256(log),
                'area_um2': json.loads(stat.read_text())['design']['area'],
                'sha256': {str(path.relative_to(ROOT)): sha256(path) for path in
                           (source, wrapper, script, stat, liberty, yosys, slang, work / 'netlist.json')},
                'input_sha256': inputs, 'verified_gate_transactions': checked}
    prefix.with_suffix('.run.json').write_text(json.dumps(manifest, indent=2) + '\n')


if __name__ == '__main__':
    main()
