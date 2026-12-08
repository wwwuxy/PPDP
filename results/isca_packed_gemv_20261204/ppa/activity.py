#!/usr/bin/env python3
"""Check gate outputs and estimate Nangate45 power from per-pin activity."""
import argparse
import copy
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.dont_write_bytecode = True
from map import HERE, REVIEW, OPENROAD, PERIOD_NS, PLATFORM, ROOT, VARIANTS, run, sha
from stimulus import ORACLE, workload

prior_path = REVIEW / 'activity.py'
spec = importlib.util.spec_from_file_location('prior_activity', prior_path)
prior = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prior)


def build_gate():
    previous = REVIEW / 'simulate.cpp'
    model = (HERE / 'local' / 'liberty_simulator.inc')
    model.write_text(previous.read_text().replace('half_period_ps = 22500;',
                                                 f'half_period_ps = {500 * PERIOD_NS};'))
    subprocess.run(['c++', '-std=c++17', '-O3', '-I', str(model.parent), HERE / 'gate.cpp',
                    '-o', HERE / 'local/gate'], cwd=HERE, check=True, timeout=60)


def power_result(path, expected_pins, disconnected):
    text = path.read_text()
    annotations = re.search(r'(?mi)^\s*saif\s+(\d+)\s*$.*?^\s*unannotated\s+(\d+)\s*$', text, re.DOTALL)
    if not annotations:
        raise ValueError(f'no SAIF annotation report in {path}')
    pins, missing = map(int, annotations.groups())
    power_start = text.index('{', annotations.end())
    reported_missing = text[annotations.end():power_start].partition('Unannotated pins:')[2].split()
    if pins != expected_pins or missing != len(disconnected) or set(reported_missing) != disconnected:
        raise ValueError(f'annotated {pins} of {pins + missing} pins, expected {expected_pins}; '
                         f'unexpected pins: {set(reported_missing) ^ disconnected}')
    data = json.JSONDecoder().raw_decode(text[power_start:])[0]
    if 'Total' not in data:
        raise ValueError(f'no total power in {path}')
    return data, {'pins_annotated': pins, 'pins_unannotated': missing,
                  'unconnected_cts_dummy_outputs': sorted(disconnected)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('variant', nargs='?', choices=VARIANTS)
    parser.add_argument('workload', nargs='?')
    parser.add_argument('--capture', type=Path)
    parser.add_argument('--stage', choices=('mapped', 'grt', 'grt-hold'), default='mapped')
    parser.add_argument('--initialization', choices=('zero', 'one', 'unknown'), default='zero')
    parser.add_argument('--build', action='store_true')
    args = parser.parse_args()
    if args.build:
        build_gate()
        return
    if not args.variant or not args.workload:
        parser.error('supply a variant and a workload, or --build')
    folder = HERE / 'local' / 'hold' if args.stage == 'grt-hold' else HERE / 'local'
    base = folder / args.variant
    netlist = base / ('netlist.json' if args.stage == 'mapped' else 'grt.json')
    top = 'posit_exchange' if args.variant == 'exchange' else 'ordered_mac'
    module = json.loads(netlist.read_text())['modules'][top]
    prior.TOP = top
    flattened = copy.copy(module)
    flattened['ports'] = {}
    for name, port in module['ports'].items():
        bits = port['bits']
        if len(bits) == 128:
            for lane in range(4):
                flattened['ports'][name + str(lane)] = dict(port, bits=bits[lane * 32:(lane + 1) * 32])
        elif len(bits) <= 32:
            flattened['ports'][name] = port
        else:
            raise ValueError(f'unexpected port width on {name}')
    stage_prefix = '' if args.stage == 'mapped' else f'{args.stage}-'
    label = f'{stage_prefix}{args.workload}-{args.initialization}'
    work = base / label
    work.mkdir(exist_ok=True)
    circuit = work / 'netlist.circuit'
    prior.circuit_description(flattened, circuit)
    vectors, stats, saif = (work / name for name in ('stimulus.txt', 'activity.txt', 'activity.saif.gz'))
    with vectors.open('w') as stream:
        for row in workload(args.variant, args.workload, args.capture):
            print(' '.join(f'{word:x}' for word in row), file=stream)
    simulation = subprocess.run([HERE / 'local/gate', circuit, vectors, stats, args.initialization],
                                check=True, text=True, stdout=subprocess.PIPE, timeout=360)
    verification = json.loads(simulation.stdout)
    annotation = prior.saif(module, stats, saif)
    if verification['duration_ps'] != annotation['duration_ps']:
        raise ValueError('gate and annotation durations disagree')
    path = work / 'power.log'
    env = dict(os.environ, PPA_TOP=top, PPA_PLATFORM=str(PLATFORM), PPA_PERIOD=str(PERIOD_NS),
               PPA_SAIF=str(saif), PPA_STAGE='mapped' if args.stage == 'mapped' else 'grt')
    run([OPENROAD, '-no_init', '-exit', HERE / 'timing.tcl'], base, path, 120, env)
    models = prior.cell_models()
    disconnected = {f'{name}/{pin}' for name, cell in module['cells'].items()
                    if name.startswith('clkload')
                    for pin in models[cell['type']][0] if not cell['connections'].get(pin)}
    power, annotation_sta = power_result(path, annotation['connected_pins'], disconnected)
    sources = [ORACLE, netlist, HERE / 'activity.py', HERE / 'gate.cpp', HERE / 'local/gate', HERE / 'stimulus.py',
               prior_path, REVIEW / 'simulate.cpp', HERE / 'timing.tcl', vectors, saif]
    if args.stage != 'mapped':
        sources.extend([HERE / 'place.tcl', base / 'grt.odb', base / 'route.guide'])
    if args.capture:
        sources.append(args.capture)
    report = {'variant': args.variant, 'stage': args.stage, 'workload': args.workload,
              'initialization': args.initialization,
              'simulation': verification, 'simulator_annotation': annotation, 'sta_annotation': annotation_sta,
              'power_w': power, 'sha256': {str(p.resolve().relative_to(ROOT)): sha(p) for p in sources}}
    destination = HERE / f'{args.variant}-{label}.json'
    destination.write_text(json.dumps(report, indent=2) + '\n')
    print(args.variant, label, verification, annotation_sta, power['Total'], flush=True)


if __name__ == '__main__':
    main()
