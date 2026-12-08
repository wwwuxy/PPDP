#!/usr/bin/env python3
"""Check the documented evidence, stage coverage, and input/output hashes."""
import json
from functools import cache

from map import HERE, ROOT, VARIANTS, sha
from summarize import ARMS


@cache
def digest(path):
    return sha(path)


def matches(hashes):
    for filename, expected in hashes.items():
        path = ROOT / filename
        if path == HERE.parent / "ordered_mac.sv" and digest(path) != expected:
            # Older physical runs archived the pre-batch MAC separately.
            path = HERE / "frozen/ordered_mac.sv"
        if digest(path) != expected:
            raise ValueError(f'artifact differs from manifest: {path}')


def main():
    summary_file = HERE / 'summary.json'
    summary = json.loads(summary_file.read_text())
    paths = set()
    stages = ('mapped', 'grt', 'grt-hold')
    if set(summary['stage']) != set(stages):
        raise ValueError('missing characterization stages')
    for stage, stage_stats in summary['stage'].items():
        if set(stage_stats['arms']) != set(ARMS) or set(stage_stats['physical']) != set(VARIANTS):
            raise ValueError(f'incomplete stage {stage}')
        for variant, physical in stage_stats['physical'].items():
            matches(physical['sha256'])
            if stage == 'grt-hold' and (physical['worst_setup_slack_ns'] <= 0 or
                                        physical['worst_hold_slack_ns'] <= 0 or
                                        physical['reported_slew_capacitance_fanout_violations']):
                raise ValueError(f'physical check failed for {variant}')
        for row in stage_stats['arms'].values():
            for block in row['blocks'].values():
                path = HERE / block['report']
                paths.add(path)
                if digest(path) != block['report_sha256']:
                    raise ValueError(f'activity changed after aggregation: {path}')
    for variant in VARIANTS:
        for filename in ('map', 'idle-zero', 'signed-zero', 'grt-hold-idle-zero', 'grt-hold-signed-zero'):
            paths.add(HERE / f'{variant}-{filename}.json')
    checked_groups = 0
    for path in sorted(paths):
        report = json.loads(path.read_text())
        matches(report['sha256'])
        if 'simulation' in report:
            simulation = report['simulation']
            if simulation['mismatches'] != 0:
                raise ValueError(f'gate simulation failed for {path}')
            checked_groups += simulation['groups']
            waveform = report['simulator_annotation']
            tool = report['sta_annotation']
            if (waveform['connected_pins'] != tool['pins_annotated'] or
                    tool['pins_unannotated'] != len(tool['unconnected_cts_dummy_outputs'])):
                raise ValueError(f'pin verification failed for {path}')
    destination = HERE / 'verification.json'
    destination.write_text(json.dumps({'report_count': len(paths), 'checked_transactions_across_runs': checked_groups,
                                       'unique_hashed_files': digest.cache_info().currsize,
                                       'summary_sha256': digest(summary_file)}, indent=2) + '\n')
    print(destination.read_text(), end='')


if __name__ == '__main__':
    main()
