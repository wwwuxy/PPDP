#!/usr/bin/env python3
"""Check the corrected activity, size, and power evidence and collect the paired metrics."""

import argparse
import json
import re

from activity import HERE, ROOT, PLATFORM, sha256


ENDPOINTS = ('dfpvu', 'fpnew-retry')
WORKLOADS = {'exact-add': (4096, 1030), 'exact-mul': (4096, 1030), 'trace-mix': (6144, 1542),
             'trace-add': (3072, 774)}


def checked_simulation(name, workload):
    path = HERE / f'{name}-{workload}-simulation.json'
    record = json.loads(path.read_text())
    results, cycles = WORKLOADS[workload]
    observed = (record['results'], record['cycles'], record['duration_ps'], record['mismatches'],
                record['min_latency_edges'], record['max_latency_edges'], record['input_stalls'])
    expected = (results, cycles, cycles * 45000, 0, 6, 6, 0)
    if observed != expected:
        raise ValueError(f'{path.name}: {observed} != {expected}')
    for name, expected in record['input_sha256'].items():
        if sha256(ROOT / name) != expected:
            raise ValueError(f'input changed after simulation: {name}')
    return record


def power(endpoint, stage, workload):
    name = f'corrected-{endpoint}-addmul-{stage}'
    simulation = checked_simulation(name, workload)
    log = HERE / f'{name}-{workload}-power.log'
    text = log.read_text()
    if re.search(r'(^Error:|\[ERROR)', text, re.MULTILINE):
        raise ValueError(f'OpenROAD error in {log.name}')
    powers_w = json.loads(text[text.rindex('\n{'):])
    annotated = int(re.search(r'^saif\s+(\d+)\s*$', text, re.MULTILINE)[1])
    unannotated = int(re.search(r'^unannotated\s+(\d+)\s*$', text, re.MULTILINE)[1])
    if (annotated != simulation['annotation']['known_pins_emitted']
            or annotated / (annotated + unannotated) < 0.995):
        raise ValueError(f'unexpected SAIF coverage in {log.name}')
    work = HERE / 'local/corrected' / endpoint / 'addmul'
    saif = work / f'{stage}-{workload}.saif.gz'
    if sha256(saif) != simulation['saif_sha256']:
        raise ValueError(f'SAIF changed after simulation: {saif.name}')
    artifacts = [log]
    if stage == 'mapped':
        artifacts += [work / 'netlist.v']
    else:
        artifacts += [work / f'{stage}.v', work / f'{stage}.odb']
    if stage == 'routed':
        routing_log = HERE / f'{name}-prepare.log'
        if 'DFPVU_ROUTE drvs=0 routed=1' not in routing_log.read_text():
            raise ValueError(f'expected complete signal route for {endpoint}')
        artifacts += [work / 'routed.spef', routing_log]
    total = powers_w['Total']
    dynamic = total['internal'] + total['switching']
    result_scale = simulation['duration_ps'] / simulation['results']
    return {'endpoint': endpoint, 'stage': stage, 'workload': workload,
            'results': simulation['results'], 'cycles': simulation['cycles'], 'clock_ns': 45,
            'power_w': powers_w, 'dynamic_w': dynamic,
            'dynamic_pj_per_result': dynamic * result_scale,
            'leakage_pj_per_result': total['leakage'] * result_scale,
            'total_pj_per_result': total['total'] * result_scale,
            'annotated_pins': annotated, 'unannotated_pins': unannotated,
            'pin_coverage': annotated / (annotated + unannotated),
            'worst_setup_slack_ns': float(re.search(r'worst slack max (-?[\d.]+)', text)[1]),
            'worst_hold_slack_ns': float(re.search(r'worst slack min (-?[\d.]+)', text)[1]),
            'reported_electrical_violations': text.count('(VIOLATED)'),
            'design_area_um2': int(re.search(r'Design area (\d+) um\^2', text)[1]),
            'sha256': {str(path.relative_to(HERE)): sha256(path) for path in artifacts}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stages', nargs='+', choices=('mapped', 'grt', 'routed'))
    args = parser.parse_args()
    area = {}
    for endpoint in ENDPOINTS:
        for mode, workload in (('add', 'exact-add'), ('mul', 'exact-mul'), ('addmul', 'trace-mix')):
            stem = f'corrected-{endpoint}-{mode}'
            run = json.loads((HERE / f'{stem}.run.json').read_text())
            if run['exit_code'] != 0:
                raise ValueError(f'failed mapping for {stem}')
            simulation = checked_simulation(f'{stem}-mapped', workload)
            if mode == 'add':
                checked_simulation(f'{stem}-mapped', 'trace-add')
            stat = json.loads((HERE / f'{stem}.stat.json').read_text())['design']
            area[stem] = {'area_um2': stat['area'], 'cells': stat['num_cells'],
                          'verification': {key: simulation[key] for key in ('workload', 'results', 'cycles')}}
    powers = [power(endpoint, stage, workload) for stage in args.stages for endpoint in ENDPOINTS
              for workload in ('exact-add', 'exact-mul', 'trace-mix')]
    summary = {'corner': {'library': 'Nangate45 typical', 'voltage_v': 1.1, 'temperature_c': 25,
                          'liberty_sha256': sha256(PLATFORM / 'Nangate45_typ.lib')},
               'area': area, 'power_estimates': powers}
    (HERE / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    for record in powers:
        print(f'{record["endpoint"]:12} {record["stage"]:6} {record["workload"]:9} '
              f'{record["power_w"]["Total"]["total"] * 1000:.6f} mW '
              f'{record["total_pj_per_result"]:.4f} pJ/result '
              f'{record["pin_coverage"]:.5%} annotated')


if __name__ == '__main__':
    main()
