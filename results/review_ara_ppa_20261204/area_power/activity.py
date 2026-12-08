#!/usr/bin/env python3
"""Create zero-delay mapped gate waveforms and compact them to pin SAIF."""

import argparse
import gzip
import hashlib
import itertools
import json
import re
import struct
import subprocess
from collections import Counter, deque
from functools import cache
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
PLATFORM = ROOT / 'software/openroad_src/test/Nangate45'
INPUTS = HERE.parents[1] / 'review_supplement_20261202/cross_format_unit/inputs'
TOP = 'BenchAddMul'


def sha256(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def read_workload(name, endpoint, destination):
    if name in {'exact-add', 'exact-mul'}:
        opcode = 1 if name == 'exact-add' else 3
        sources = [INPUTS / f'tail-op{opcode}-n1024.bin',
                   *(INPUTS / f'exact-op{opcode}-{seed}.bin' for seed in ('43525531', '43525532', '43525533'))]
    elif name in {'trace-mix', 'trace-add'}:
        opcodes = (1, 3) if name == 'trace-mix' else (1,)
        sources = [INPUTS / f'trace-{model}-op{opcode}-43525531.bin'
                   for model in ('qwen3-0.6b', 'gemma3-1b', 'phi4-mini')
                   for opcode in opcodes]
    else:
        raise ValueError(f'unknown workload {name}')
    streams = [list(struct.iter_unpack('<28I', path.read_bytes())) for path in sources]
    indices = (slice(4, 12), slice(20, 24)) if endpoint == 'fpnew-retry' else (
        slice(12, 20), slice(24, 28))
    with destination.open('w') as output:
        for rows in zip(*streams, strict=True):
            for row in rows:
                row_id, op, _, active = row[:4]
                if active != 4 or op not in (1, 3) or row_id < 1:
                    raise ValueError('invalid four-lane reference input')
                words = (op, *row[indices[0]], *row[indices[1]])
                output.write(' '.join(f'{word:x}' for word in words) + '\n')
    return {str(path.relative_to(ROOT)): sha256(path) for path in sources}


def cell_models():
    text = (PLATFORM / 'Nangate45_typ.lib').read_text()
    parts = re.split(r'^  cell \((\w+)\) \{', text, flags=re.MULTILINE)
    models = {}
    for name, body in zip(parts[1::2], parts[2::2], strict=True):
        functions = {}
        pins = re.split(r'^\tpin \((\w+)\) \{', body, flags=re.MULTILINE)
        for pin, section in zip(pins[1::2], pins[2::2], strict=True):
            expression = re.search(r'^\s*function\s*:\s*"([^"]+)"', section, re.MULTILINE)
            if expression:
                functions[pin] = expression[1]
        ff = re.search(r'^\tff\s*\(.*?\{(.*?)^\t\}', body, re.MULTILINE | re.DOTALL)
        if ff:
            attributes = dict(re.findall(r'^\s*(\w+)\s*:\s*"([^"]+)"', ff[1], re.MULTILINE))
        else:
            attributes = None
        models[name] = (functions, attributes)
    return models


@cache
def truth_table(expression):
    names = tuple(sorted(set(re.findall(r'\b[A-Za-z]\w*\b', expression))))
    if not re.fullmatch(r'[\w ()!&|^01]+', expression):
        raise ValueError(f'unsupported liberty function {expression}')
    code = compile(expression.replace('!', '~'), '<Nangate45 liberty>', 'eval')
    states = []
    for values in itertools.product(range(3), repeat=len(names)):
        resolutions = itertools.product(*((0, 1) if x == 2 else (x,) for x in values))
        results = {eval(code, {'__builtins__': {}}, dict(zip(names, concrete))) & 1
                   for concrete in resolutions}
        states.append(str(results.pop() if len(results) == 1 else 2))
    return names, ''.join(states)


def net_id(bit):
    return bit + 1 if isinstance(bit, int) else {'0': 0, '1': 1, 'x': 2, 'z': 2}[bit]


def circuit_description(module, destination):
    gates = []
    flops = []
    drivers = {}
    models = cell_models()
    physical_only = {'ANTENNA_X1', 'TAPCELL_X1'}
    cells = module['cells']
    net_count = max(net_id(bit) for net in module['netnames'].values() for bit in net['bits']) + 1
    input_nets = {net_id(bit) for port in module['ports'].values()
                  if port['direction'] == 'input' for bit in port['bits']}
    available = {0, 1, 2} | input_nets
    for cell in cells.values():
        kind = cell['type']
        functions, ff = models[kind]
        connections = {port: net_id(bits[0]) for port, bits in cell['connections'].items() if bits}
        if any(len(bits) > 1 for bits in cell['connections'].values()):
            raise ValueError(f'non-scalar mapped pin in {kind}')
        if ff:
            allowed = {'clocked_on', 'next_state', 'clear'}
            if (set(ff) - allowed or ff['clocked_on'] != 'CK' or ff['next_state'] != 'D'
                    or ff.get('clear') not in (None, '!RN') or functions != {'Q': 'IQ', 'QN': 'IQN'}):
                raise ValueError(f'unsupported mapped sequential cell {kind}: {ff} {functions}')
            q, qn = [connections.get(pin, -1) for pin in ('Q', 'QN')]
            if q >= 0:
                available.add(q)
            if qn >= 0:
                available.add(qn)
            flops.append((connections['D'], connections['CK'], connections.get('RN', 1), q, qn))
            continue
        if not functions and not (kind in physical_only or kind.startswith('FILL')):
            raise ValueError(f'no logic model for mapped cell {kind}')
        for port, expression in functions.items():
            if port not in connections:
                continue
            output = connections[port]
            pins, table = truth_table(expression)
            inputs = [connections[pin] for pin in pins]
            if output in drivers or output in available:
                raise ValueError(f'multiple gate drivers on circuit net {output}')
            drivers[output] = len(gates)
            gates.append((output, table, inputs))

    # Every gate is evaluated after the combinational drivers of its inputs.
    pending = [0] * len(gates)
    dependents = [[] for _ in gates]
    for index, (_, _, inputs) in enumerate(gates):
        for net in inputs:
            if net in drivers:
                pending[index] += 1
                dependents[drivers[net]].append(index)
    queue = deque(index for index, count in enumerate(pending) if count == 0)
    order = []
    while queue:
        index = queue.popleft()
        order.append(index)
        for dependent in dependents[index]:
            pending[dependent] -= 1
            if pending[dependent] == 0:
                queue.append(dependent)
    if len(order) != len(gates):
        raise ValueError('combinational feedback in mapped endpoint')

    with destination.open('w') as output:
        print(net_count, len(gates), len(flops), len(module['ports']), file=output)
        for index in order:
            net, table, inputs = gates[index]
            print(net, table, len(inputs), *inputs, file=output)
        for flop in flops:
            print(*flop, file=output)
        for name, port in module['ports'].items():
            print(name, len(port['bits']), *(net_id(bit) for bit in port['bits']), file=output)
    return dict(sorted(Counter(cell['type'] for cell in cells.values()).items()))


def escape(name):
    return re.sub(r'[^A-Za-z0-9_$\[\].]', lambda match: '\\' + match[0], name)


def saif(module, statistics, destination):
    with statistics.open() as source:
        duration = int(next(source))
        counts = [tuple(map(int, line.split())) for line in source]
    known = 0
    omitted_unknown = 0
    connected = 0

    def record(name, bit):
        nonlocal known, omitted_unknown, connected
        connected += 1
        t1, tx, tc = counts[net_id(bit)]
        if tx:
            omitted_unknown += 1
            return None
        known += 1
        return f'({escape(name)} (T0 {duration - t1}) (T1 {t1}) (TX 0) (TC {tc}))\n'

    # Use instance pin names for cells, so aliasing of internal Verilog wires does
    # not change coverage. Top-level vector port spellings are bit-select names.
    with gzip.open(destination, 'wt', compresslevel=3) as output:
        output.write('(SAIFILE\n(SAIFVERSION "2.0")\n(DIRECTION "backward")\n'
                     f'(DIVIDER /)\n(TIMESCALE 1 ps)\n(DURATION {duration})\n'
                     f'(INSTANCE {TOP}\n(NET\n')
        for port, data in module['ports'].items():
            bits = data['bits']
            for index, bit in enumerate(bits):
                name = port if len(bits) == 1 else f'{port}[{index}]'
                line = record(name, bit)
                if line:
                    output.write(line)
        output.write(')\n')
        for instance, cell in module['cells'].items():
            records = [record(pin, bits[0]) for pin, bits in cell['connections'].items() if bits]
            lines = ''.join(line for line in records if line)
            if lines:
                output.write(f'(INSTANCE {escape(instance)}\n(NET\n{lines}))\n')
        output.write('))\n')
    return {'connected_pins': connected, 'known_pins_emitted': known,
            'unknown_pins_omitted': omitted_unknown, 'duration_ps': duration}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('endpoint', choices=('dfpvu', 'fpnew-retry'))
    parser.add_argument('stage', choices=('mapped', 'grt', 'routed'))
    parser.add_argument('--variant', choices=('frozen', 'addmul', 'add', 'mul'), default='frozen')
    parser.add_argument('--initialization', choices=('unknown', 'zero', 'one'), default='zero')
    parser.add_argument('workloads', nargs='+', choices=('exact-add', 'exact-mul', 'trace-mix', 'trace-add'))
    args = parser.parse_args()
    if args.variant == 'frozen':
        work = HERE / 'local' / args.endpoint
        report_prefix = args.endpoint
    else:
        work = HERE / 'local' / 'corrected' / args.endpoint / args.variant
        report_prefix = f'corrected-{args.endpoint}-{args.variant}'
    circuit_json = work / f'{args.stage}.json'
    module = json.loads(circuit_json.read_text())['modules'][TOP]
    circuit = work / f'{args.stage}.circuit'
    cells = circuit_description(module, circuit)
    for workload in args.workloads:
        label = workload if args.initialization == 'zero' else f'{workload}-init-{args.initialization}'
        prefix = work / f'{args.stage}-{label}'
        vectors = prefix.with_suffix('.vectors')
        inputs = read_workload(workload, args.endpoint, vectors)
        statistics = prefix.with_suffix('.activity')
        trace = prefix.with_suffix('.saif.gz')
        capture = subprocess.run([HERE / 'local/simulate', circuit, vectors, statistics,
                                  args.initialization], check=True, text=True, stdout=subprocess.PIPE)
        result = json.loads(capture.stdout)
        annotation = saif(module, statistics, trace)
        if result['duration_ps'] != annotation['duration_ps']:
            raise ValueError('simulation and annotation durations disagree')
        result.update({'stage': args.stage, 'endpoint': args.endpoint, 'workload': workload,
                       'variant': args.variant,
                       'model': 'zero-delay functional logic from Nangate45 Liberty',
                       'initialization_for_X_and_unreset_flops': args.initialization,
                       'input_sha256': inputs, 'cells': cells, 'annotation': annotation,
                       'circuit_json_sha256': sha256(circuit_json), 'saif_sha256': sha256(trace)})
        summary = HERE / f'{report_prefix}-{args.stage}-{label}-simulation.json'
        summary.write_text(json.dumps(result, indent=2) + '\n')
        print(f'{args.endpoint} {args.stage} {workload}: {result["results"]} checked, '
              f'{result["cycles"]} cycles, {annotation["known_pins_emitted"]} pins', flush=True)


if __name__ == '__main__':
    main()
