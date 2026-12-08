#!/usr/bin/env python3
"""Summarize checked arithmetic/exchange energy and conditional read-cost crossovers."""
import argparse
import json
from pathlib import Path
import re

from map import HERE, PERIOD_NS, ROOT, VARIANTS, sha

TRACE = 'qwen3-0.6b-mlp-down_proj-32x256-t32'
ARMS = {'p16': ('posit', True, 1024), 'p16-expanded': ('posit', True, 2048),
        'fp16': ('ieee', False, 1024), 'bf16': ('ieee', False, 1024),
        'fp32': ('ieee', False, 2048)}


def physical(stage, variant):
    if stage == 'mapped':
        base = HERE / 'local' / variant
        report = base / 'timing.log'
        area = json.loads((HERE / f'{variant}-map.json').read_text())['area_um2']
        artifacts = (base / 'stat.json', base / 'netlist.v', base / 'netlist.json')
    else:
        folder = HERE / 'local' / 'hold' if stage == 'grt-hold' else HERE / 'local'
        base = folder / variant
        report = base / 'place.log'
        area = int(re.search(r'Design area (\d+) um\^2', report.read_text())[1])
        artifacts = (base / 'grt.v', base / 'grt.json', base / 'grt.odb', base / 'route.guide')
    text = report.read_text()
    setup = float(re.search(r'worst slack max (-?[\d.]+)', text)[1])
    hold = float(re.search(r'worst slack min (-?[\d.]+)', text)[1])
    if stage == 'grt-hold' and (setup < 0 or hold < 0):
        raise ValueError('negative setup or hold slack in the hold-repaired stage')
    electrical_violations = None if stage == 'mapped' else text.count('(VIOLATED)')
    return {'area_um2': area, 'worst_setup_slack_ns': setup, 'worst_hold_slack_ns': hold,
            'reported_slew_capacitance_fanout_violations': electrical_violations,
            'max_setup_path_ns': PERIOD_NS - setup,
            'sha256': {str(p.relative_to(ROOT)): sha(p) for p in (*artifacts, report)}}


def activity(stage, variant, trace):
    prefix = '' if stage == 'mapped' else f'{stage}-'
    path = HERE / f'{variant}-{prefix}qwen-{trace}-zero.json'
    report = json.loads(path.read_text())
    s = report['simulation']
    if s['mismatches'] or s['cycles'] != s['input_cycles'] or s['cycles'] * PERIOD_NS * 1000 != s['duration_ps']:
        raise ValueError(f'invalid capture for {trace}')
    annotation = report['sta_annotation']
    if annotation['pins_annotated'] != report['simulator_annotation']['connected_pins']:
        raise ValueError(f'incomplete pin activity for {trace}')
    power = report['power_w']['Total']
    duration = s['duration_ps']
    return {'cycles': s['cycles'], 'groups_checked': s['groups'], 'words_checked': s['word_results_checked'],
            'fused_steps': s['fused_steps'], 'output_latency_edges': s['max_latency_edges'],
            'pins_annotated': annotation['pins_annotated'],
            'unused_dummy_outputs': annotation['pins_unannotated'],
            'internal_pj': power['internal'] * duration, 'switching_pj': power['switching'] * duration,
            'dynamic_pj': (power['internal'] + power['switching']) * duration,
            'leakage_pj': power['leakage'] * duration, 'total_pj': power['total'] * duration,
            'report': path.name, 'report_sha256': sha(path)}


def aggregate(stage):
    variants = {variant: physical(stage, variant) for variant in VARIANTS}
    arms = {}
    for name, (variant, has_exchange, weight_beats) in ARMS.items():
        mac = activity(stage, variant, f'{name}-mac')
        blocks = {'mac': mac}
        if has_exchange:
            blocks['exchange'] = activity(stage, 'exchange', f'{name}-exchange')
            ex = blocks['exchange']
            if mac['cycles'] != ex['cycles'] or ex['groups_checked'] != 72 or ex['words_checked'] != 288:
                raise ValueError(f'invalid exchange coverage for {name}')
        count = 32 * 256
        if mac['fused_steps'] != count or mac['words_checked'] != count // 4:
            raise ValueError(f'invalid accumulation coverage for {name}')
        energies = {key: sum(block[key] for block in blocks.values()) for key in
                    ('internal_pj', 'switching_pj', 'dynamic_pj', 'leakage_pj', 'total_pj')}
        arms[name] = {'weight_read_beats': weight_beats, 'activation_read_beats': 64,
                      'output_write_beats': 8, 'cycles': mac['cycles'], 'blocks': blocks, **energies,
                      'total_pj_per_mac_over_trace': energies['total_pj'] / count,
                      'dynamic_pj_per_mac_over_trace': energies['dynamic_pj'] / count}
    p16, fp32 = arms['p16'], arms['fp32']
    saved_beats = fp32['weight_read_beats'] - p16['weight_read_beats']
    crossover = {'avoided_weight_read_beats': saved_beats,
                 'total_pj_per_avoided_weight_read': (p16['total_pj'] - fp32['total_pj']) / saved_beats,
                 'dynamic_pj_per_avoided_weight_read': (p16['dynamic_pj'] - fp32['dynamic_pj']) / saved_beats}
    return {'physical': variants, 'arms': arms, 'p16_vs_fp32_conditional_crossover': crossover}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stages', nargs='+', choices=('mapped', 'grt', 'grt-hold'),
                        default=('mapped', 'grt', 'grt-hold'))
    args = parser.parse_args()
    report = {'trace_shape': TRACE, 'regular_memory_period_cycles': 4, 'memory_response_latency_cycles': 12,
              'schedule': 'streaming', 'clock_period_ns': PERIOD_NS,
              'process': 'Nangate45 typical', 'temperature_c': 25, 'supply_v': 1.1,
              'stage': {stage: aggregate(stage) for stage in args.stages}}
    (HERE / 'summary.json').write_text(json.dumps(report, indent=2) + '\n')
    for stage, result in report['stage'].items():
        print(stage, [(name, round(arm['total_pj'] / 1000, 3)) for name, arm in result['arms'].items()],
              result['p16_vs_fp32_conditional_crossover'])


if __name__ == '__main__':
    main()
