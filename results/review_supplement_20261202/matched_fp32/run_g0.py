#!/usr/bin/env python3
"""Build and record the isolated native-RTL FP32 normal-domain correctness gate."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
from datetime import datetime, timezone


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    here = Path(__file__).resolve().parent
    repo = here.parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build-dir', type=Path, default=Path('/tmp/dfpvu-matched-fp32-20261202'))
    parser.add_argument('--requests-per-seed', type=int, default=1000)
    parser.add_argument('--skip-build', action='store_true')
    args = parser.parse_args()
    for directory in ('inputs', 'stdout', 'events'):
        (here / directory).mkdir(exist_ok=True)
    rtl = repo / 'results/review_supplement_20261202/local/verified/vsrc/PvuTop.sv'
    verilator = repo.parent / 'software/verilator_src/bin/verilator'
    env = dict(os.environ, VERILATOR_ROOT=str(verilator.parent.parent))
    commands = []

    def run(name, command):
        log = here / 'stdout' / f'{name}.txt'
        print(f'{name}: {shlex.join(map(str, command))}', flush=True)
        with log.open('w') as stream:
            stream.write('$ ' + shlex.join(map(str, command)) + '\n')
            stream.flush()
            result = subprocess.run(list(map(str, command)), cwd=repo, env=env,
                                    stdout=stream, stderr=subprocess.STDOUT)
            stream.write(f'\nexit_code={result.returncode}\n')
        commands.append({'name': name, 'argv': list(map(str, command)),
                         'cwd': str(repo), 'exit_code': result.returncode,
                         'stdout': str(log.relative_to(repo))})
        (here / 'commands.json').write_text(json.dumps(commands, indent=2) + '\n')
        print(f'{name}: exit={result.returncode}', flush=True)
        return result.returncode

    sources = [rtl, here / 'main_g0.cpp', here / 'run_g0.py',
               *sorted((here / 'reference').glob('*.py')),
               *sorted((repo / 'src/main/scala/pvu').glob('*.scala'))]
    manifest = {
        'started_utc': datetime.now(timezone.utc).isoformat(),
        'boundary': 'DFPVU native PvuTop direct four-element ready/valid arithmetic',
        'configuration': {'Isposit': False, 'Outposit': False, 'float_mode': 3,
                          'src_posit_width': 32, 'dst_posit_width': 32, 'vector_size': 4,
                          'opcodes': {'ADD': 1, 'MUL': 3}},
        'rounding_contract': 'round-to-nearest ties-to-even',
        'domain': 'finite_normal_inputs_and_finite_normal_nonzero_output',
        'golden': 'Python integer exact arithmetic and one RNE pack; independent Fraction/bisection cross-check',
        'exclusions': 'inputs/excluded.jsonl records domain exclusions and unexecuted boundary strata',
        'timing': 'pre-rising-edge handshake sampling; initial reset edges excluded; end-start+1 diagnostic cycles',
        'calendar': 'same edge phase despite stalls; pending source payload/valid held until handshake',
        'scope': f'initial screening: {args.requests_per_seed} four-element requests per seed per operation, below full design 4096 minimum',
        'environment': {'VERILATOR_ROOT': env['VERILATOR_ROOT']},
        'git_head': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=repo, text=True).strip(),
        'tools': {'verilator': subprocess.check_output([str(verilator), '--version'], env=env, text=True).strip(),
                  'python': sys.version, 'compiler': subprocess.check_output(['c++', '--version'], text=True).splitlines()[0]},
        'source_sha256_before': {str(p.relative_to(repo)): sha(p) for p in sources},
        'source_note': 'Generated RTL is frozen verified checkpoint; Scala hashes describe current source provenance only.',
        'performance_ratios_generated': False,
        'rtl_resource_closure': 'Frozen PvuTop.sv embeds cf_math_pkg/LZC; do not separately compile lzc.sv.',
        'oracle_test_red_observation': {'stub_returned_zero': True, 'literal_fixture_failures': 13, 'exit_code': 1},
    }
    (here / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    prerequisite = [
        ('oracle-fixtures', [sys.executable, '-m', 'unittest', 'discover', '-s', here / 'reference', '-p', 'test_fp32_reference.py']),
        ('generate-vectors', [sys.executable, here / 'reference/generate_fp32_vectors.py', '--output', here / 'inputs', '--requests-per-seed', args.requests_per_seed]),
        ('oracle-crosscheck', [sys.executable, here / 'reference/check_reference.py', here / 'inputs/g0.bin']),
    ]
    for name, command in prerequisite:
        if run(name, command):
            return 2
    manifest['input_sha256'] = {str(p.relative_to(repo)): sha(p) for p in sorted((here / 'inputs').iterdir()) if p.is_file()}
    (here / 'resolved-sources.f').write_text(str(rtl) + '\n' + str(here / 'main_g0.cpp') + '\n')
    (here / 'resolved-includes.txt').write_text('No additional RTL include directories; frozen PvuTop.sv embeds its LZC resource.\n')
    if not args.skip_build:
        command = [verilator, '--cc', '--exe', '--build', '--assert', '--top-module', 'PvuTop',
                   '--Mdir', args.build_dir, '-j', '2', '-Wno-fatal', '-Wno-DECLFILENAME',
                   '-Wno-PINCONNECTEMPTY', '-Wno-UNUSEDSIGNAL', '-Wno-UNOPTFLAT',
                   '-CFLAGS', '-std=c++17 -O2', rtl, here / 'main_g0.cpp']
        if run('build', command):
            manifest['status'] = 'BUILD_FAIL'
            (here / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
            return 2
    executable = args.build_dir / 'VPvuTop'
    manifest['executable_sha256'] = sha(executable)
    results = []
    # Keep the smoke failure and all random-domain failures. A G0 failure blocks
    # FPnew/ratio work, while the remaining G0 runs characterize the same failure.
    for name, vectors, mode in [('routing-sat', 'routing.bin', 'sat'),
                                ('first-add', 'first-add.bin', 'sat'),
                                ('first-mul', 'first-mul.bin', 'sat'),
                                ('smoke-sat', 'smoke.bin', 'sat'),
                                ('g0-sat', 'g0.bin', 'sat'),
                                ('g0-gap', 'g0.bin', 'gap'),
                                ('g0-stall', 'g0.bin', 'stall'),
                                ('g0-random', 'g0.bin', 'random')]:
        code = run(name, [executable, here / 'inputs' / vectors, here / 'events' / name, mode])
        summary_path = here / 'events' / f'{name}-summary.json'
        if not summary_path.exists():
            raise RuntimeError(f'{name} did not create a summary (exit {code})')
        result = json.loads(summary_path.read_text())
        if result['exit_code'] != code:
            raise RuntimeError(f'{name} summary/exit mismatch')
        results.append({'name': name, **result})
    manifest['source_sha256_after'] = {str(p.relative_to(repo)): sha(p) for p in sources}
    manifest['sources_unchanged_during_run'] = manifest['source_sha256_before'] == manifest['source_sha256_after']
    manifest['completed_utc'] = datetime.now(timezone.utc).isoformat()
    manifest['status'] = 'G0_FAIL' if any(r['exit_code'] for r in results) else 'G0_INITIAL_SCREEN_PASS'
    manifest['next_stage'] = 'STOP: no FPnew performance ratio until independent correctness gates pass'
    (here / 'summary.json').write_text(json.dumps(results, indent=2) + '\n')
    (here / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(json.dumps({'status': manifest['status'], 'runs': results}, indent=2))
    return 1 if manifest['status'] == 'G0_FAIL' else 0


if __name__ == '__main__':
    sys.exit(main())
