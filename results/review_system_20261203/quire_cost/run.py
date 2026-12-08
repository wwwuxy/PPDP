#!/usr/bin/env python3
"""Verify and map exact-quire and rounded one-lane accumulation with comparable controls."""
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess

import numpy as np


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SUPPLEMENT = ROOT / 'results/review_supplement_20261202'
PINNED = SUPPLEMENT / 'local'
FROZEN = PINNED / 'followup-final-gemm/vsrc/PvuTop.sv'
SOFTPOSIT = PINNED / 'SoftPosit-rne-corrected'
ARCHIVE = PINNED / 'softposit-native/libsoftposit-ref.a'
PLATFORM = ROOT.parent / 'software/openroad_src/test/Nangate45'
LIB = PLATFORM / 'Nangate45_typ.lib'
VERILATOR = ROOT.parent / 'software/verilator_src/bin/verilator'
YOSYS = PINNED / 'yosys-plugin-enabled/yosys'
PLUGIN = PINNED / 'yosys-slang/build/slang.so'
OPENROAD = ROOT.parent / 'software/bin/openroad'
BOOST = ROOT.parent / 'software/mamba/envs/ordeps/include'
LOCAL = HERE / 'local'
LOGS = HERE / 'logs'
RTL = HERE / 'update.sv'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def log_run(args, name, env=None):
    log = LOGS / f'{name}.txt'
    with log.open('x') as out:
        print(shlex.join(map(str, args)), file=out, flush=True)
        subprocess.run(args, cwd=LOCAL, env=env, stdout=out, stderr=subprocess.STDOUT,
                       timeout=170, check=True)
    return log


def prepare_fixture():
    accuracy = SUPPLEMENT / 'quire_reference'
    manifest = accuracy / 'manifest.json'
    dots = accuracy / 'dots.csv'
    samples = json.loads(manifest.read_text())['samples']
    sources = {str(path.relative_to(ROOT)): sha(path) for path in (manifest, dots)}
    with dots.open() as stream:
        records = {row['profile']: row for row in csv.DictReader(stream)
                   if row['sample'] == '0' and row['module'] == 'mlp.down_proj'}
    fixture = LOCAL / 'reference-chains.txt'
    with fixture.open('w') as output:
        for s in samples:
            if s['module'] != 'mlp.down_proj':
                continue
            path = ROOT / s['encoded_sample']
            sources[str(path.relative_to(ROOT))] = sha(path)
            assert sources[str(path.relative_to(ROOT))] == s['encoded_sample_sha256']
            row = records[s['profile']]
            with np.load(path) as encoded:
                a, b = (encoded[f'{field}_p32_bits'][0] for field in ('input', 'weight'))
                assert tuple(encoded['coordinates'][0]) == (int(row['token']), int(row['channel']))
            assert a.shape == b.shape == (int(row['k']),)
            print(s['profile'], len(a), int(row['ordered_p32_hex'], 16), row['Q_integer_units_2^-240'], file=output)
            for x, y in zip(a, b):
                print(int(x), int(y), file=output)
    return fixture, sources


def verify():
    fixture, sources = prepare_fixture()
    obj = LOCAL / 'obj'
    cpp = HERE / 'verify.cpp'
    flags = (f'-std=c++17 -O2 -I{ROOT} -I{BOOST} -I{SOFTPOSIT}/source/include '
             f'-I{SOFTPOSIT}/source/8086-SSE -I{SOFTPOSIT}/build/Linux-x86_64-GCC')
    env = dict(os.environ, VERILATOR_ROOT=str(VERILATOR.parent.parent))
    args = [VERILATOR, '--cc', '--exe', '--build', '--top-module', 'UpdateProbe',
            '--Mdir', obj, '-j', '3', '-Wno-fatal', '-CFLAGS', flags, '-LDFLAGS', ARCHIVE,
            FROZEN, RTL, cpp]
    compile_log = log_run(args, 'verilate', env)
    test_log = log_run([obj / 'VUpdateProbe', fixture], 'verify', env)
    assert 'status=PASS' in test_log.read_text()
    extra = {os.path.relpath(path, ROOT): sha(path) for path in
             (FROZEN, RTL, cpp, ARCHIVE, VERILATOR, fixture, obj / 'VUpdateProbe',
              ROOT / 'tools/validate_p32_fma_reference.cpp')}
    return {'inputs': {**sources, **extra}, 'build_log_sha256': sha(compile_log), 'test_log_sha256': sha(test_log)}


def map_cost(top):
    work = LOCAL / top
    work.mkdir()
    netlist = work / 'mapped.v'
    stat = work / 'stat.json'
    ys = work / 'synth.ys'
    ys.write_text(f'''read_slang --ignore-assertions --top {top} {FROZEN} {RTL}
hierarchy -check -top {top}
synth -top {top} -flatten -noabc
dfflibmap -liberty {LIB}
read_liberty -lib {LIB}
abc -fast -liberty {LIB} -D 45000
clean
hierarchy -check -top {top}
check -mapped -assert
tee -o {stat} stat -json -liberty {LIB}
write_verilog -noattr -noexpr {netlist}
''')
    synth_log = log_run([YOSYS, '-m', PLUGIN, '-Q', '-T', '-s', ys], f'{top}-synthesis')
    timing = work / 'timing.tcl'
    timing.write_text(f'''read_liberty {LIB}
read_lef {PLATFORM / 'Nangate45_tech.lef'}
read_lef {PLATFORM / 'Nangate45_stdcell.lef'}
read_verilog {netlist}
link_design {top}
create_clock -name clk -period 45 [get_ports clk_i]
set_input_delay 0 -clock clk [get_ports {{a_i* b_i* clear_i enable_i}}]
set_output_delay 0 -clock clk [all_outputs]
puts STA_ALL_PATHS
report_checks -path_delay max -group_path_count 1 -format full -digits 6
puts STA_FEEDBACK
report_checks -path_delay max -from [all_registers] -to [all_registers] -group_path_count 1 -format full -digits 6
exit
''')
    timing_log = log_run([OPENROAD, '-no_init', '-no_splash', '-exit', timing], f'{top}-timing')
    data = json.loads(stat.read_text())['modules'][f'\\{top}']
    before, after = timing_log.read_text().split('STA_FEEDBACK\n')
    match = r'^\s*([\d.]+)\s+data arrival time'
    from_ports = float(re.search(match, before, flags=re.M)[1])
    feedback = float(re.search(match, after, flags=re.M)[1])
    return {'top': top, 'cells': data['num_cells'], 'cell_area_um2': data['area'],
            'dff_cells': sum(n for cell, n in data['num_cells_by_type'].items() if cell.startswith('DFF')),
            'longest_path_arrival_ns': from_ports, 'feedback_arrival_ns': feedback,
            'source_sha256': {os.path.relpath(path, ROOT): sha(path) for path in
                              (FROZEN, RTL, YOSYS, PLUGIN, LIB, OPENROAD, ys, timing, netlist)},
            'mapped_stat_sha256': sha(stat), 'synthesis_log_sha256': sha(synth_log),
            'timing_log_sha256': sha(timing_log)}


def main():
    LOCAL.mkdir(exist_ok=True)
    LOGS.mkdir(exist_ok=True)
    assert sha(FROZEN) == 'c755cedbf8187bf7a65b064b3723283c014540c88dd9caca553501a0e3d483d6'
    with ThreadPoolExecutor(max_workers=3) as pool:
        functions = [pool.submit(verify), pool.submit(map_cost, 'Ordered32Accumulator'),
                     pool.submit(map_cost, 'Quire512Accumulator')]
        verified, ordered, quire = [future.result() for future in functions]
    record = {'verification': verified, 'period_ns': 45, 'parasitics': 'cell-only, no wire RC',
              'scope': 'combinational update and one synchronous feedback state with clear and enable',
              'mapped': [ordered, quire]}
    (HERE / 'measurement.json').write_text(json.dumps(record, indent=2) + '\n')
    print(json.dumps(record, indent=2))


if __name__ == '__main__':
    main()
