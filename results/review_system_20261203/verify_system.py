#!/usr/bin/env python3
"""Recheck the end-to-end cycle observations before computing speedups."""
import csv
import json
from pathlib import Path
import re
import subprocess

from experiment import HERE, LOCAL, SHAPES, sha


def read(name):
    return json.loads((HERE / name).read_text())


def check(rows):
    for row in rows:
        assert row['verified'] and row['exit_code'] == 0
        assert row['values']['mismatches'] == 0 and row['values']['vlen_bytes'] == 512
        assert 'SUCCESS' in (HERE / row['log']).read_text()
        assert sha(HERE / row['log']) == row['log_sha256']
        binary = Path(row['command'][0])
        assert sha(binary) == row['executable_sha256']


def verify_elf(path):
    output = subprocess.check_output(['readelf', '-W', '-l', path], text=True)
    segments = re.findall(r'^\s*LOAD\s+0x\w+\s+0x\w+\s+0x(\w+)\s+0x\w+\s+0x(\w+)', output, re.M)
    assert segments
    for start, length in segments:
        base = int(start, 16)
        assert 0x80000000 <= base < base + int(length, 16) <= 0x80100000


def main():
    invalid, = read('red-results.json')
    assert invalid['exit_code'] == 3 and not invalid['verified']
    assert 'DFPVU command interface failed' in (HERE / invalid['log']).read_text()
    stock = read('stock-results.json')
    integrated = read('integrated-baseline-results.json')
    serial = read('integrated-results.json')
    check(stock + integrated + serial)
    fastest = min(stock, key=lambda record: record['values']['cycles'])
    assert fastest['name'] == 'ara-vl128-unordered'
    assert all(row['values'] == next(item['values'] for item in stock if item['name'] == row['name'])
               for row in integrated)

    summary = []
    for cohort, (m, k) in SHAPES.items():
        prefix = '' if cohort == 'main' else f'{cohort}-'
        rows = read('streaming-results.json' if cohort == 'main' else f'streaming-{cohort}-results.json')
        lookup = {row['name']: row for row in rows}
        assert set(lookup) == {'dfpvu', fastest['name']}
        check(rows)
        inputs = read(f'{prefix}inputs.json')['fp32']
        work = LOCAL if cohort == 'main' else LOCAL / cohort
        for fixture, count in (('matrix', m * k), ('vector', k), ('expected', m)):
            path = work / f'fp32-{fixture}.bin'
            assert path.stat().st_size == 4 * count and sha(path) == inputs[fixture]['sha256']
        model = {row['name']: row for row in read(f'{prefix}elf-manifest.json')}
        for name, run in lookup.items():
            program = model[name]
            path = work / f'{name}.elf'
            verify_elf(path)
            assert sha(path) == program['sha256'] == run['elf_sha256']
            assert program['expected_checksum'] == inputs['expected_checksum'] == run['values']['checksum']
        dfpvu = lookup['dfpvu']['values']['cycles']
        ara = lookup[fastest['name']]['values']['cycles']
        if cohort == 'main':
            assert ara == fastest['values']['cycles']
            assert lookup['dfpvu']['elf_sha256'] == serial[0]['elf_sha256'] == invalid['elf_sha256']
        summary.append({'M': m, 'K': k, 'fp32_bits_checked_per_kernel': m, 'ara_cycles': ara,
                        'dfpvu_cycles': dfpvu, 'cycle_speedup': ara / dfpvu})
    summary.sort(key=lambda row: row['M'] * row['K'])
    with (HERE / 'system-cycles.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=summary[0])
        writer.writeheader()
        writer.writerows(summary)
    report = {'verified': True, 'same_elf_negative_control_exit': invalid['exit_code'],
              'selected_baseline': fastest['name'], 'serial_dfpvu_cycles': serial[0]['values']['cycles'],
              'streamed_dfpvu_cycles': next(row['dfpvu_cycles'] for row in summary if row['K'] == 256),
              'gemv': summary, 'rtl_sha256': read('stream-build.json')['rtl_sha256']}
    (HERE / 'system-verification.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
