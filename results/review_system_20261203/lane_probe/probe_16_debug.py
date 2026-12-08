#!/usr/bin/env python3
"""Probe the 16-lane arithmetic with a diagnostic CIRCT emission mode."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess

from run_probe import HERE, REPO, SHARED, generate_driver


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--no-dedup', action='store_true')
    args = parser.parse_args()
    variant = 'no-dedup' if args.no_dedup else 'debug'
    extra = ['--disable-opt']
    if args.no_dedup:
        extra += ['--no-dedup', '--verbose-pass-executions']
    work = HERE / f'local/lanes-16-{variant}'
    work.mkdir()
    source = work / 'source'
    shutil.copytree(REPO / 'src', source / 'src')
    for name in ('build.sbt', 'makefile', '.config', 'clean_line.py'):
        shutil.copy2(REPO / name, source / name)
    (source / 'project').mkdir()
    shutil.copy2(REPO / 'project/build.properties', source / 'project/build.properties')
    top = source / 'src/main/scala/pvu/Elaborate.scala'
    original = top.read_text()
    assert original.count('MAX_VECTOR_SIZE = 4,') == 1
    top.write_text(original.replace('MAX_VECTOR_SIZE = 4,', 'MAX_VECTOR_SIZE = 16,')
                   .replace('"--disable-all-randomization"',
                            ', '.join(map(json.dumps, ['--disable-all-randomization', *extra]))))
    driver = generate_driver(16, work)
    verilator = REPO.parent / 'software/verilator_src/bin/verilator'
    env = dict(os.environ, PATH=f'{SHARED / "bin"}:{os.environ["PATH"]}',
               CHISEL_FIRTOOL_PATH=str(SHARED / 'bin'), DFPVU_PRESERVE_AGGREGATE='none',
               VERILATOR_ROOT=str(verilator.parent.parent))
    rtl = source / 'vsrc/PvuTop.sv'
    stages = [('elaborate', ['make', 'verilog']),
              ('build', [verilator, '--cc', '--exe', '--build', '--assert', '--top-module', 'PvuTop',
                         '--Mdir', work / 'obj', '-j', '8', '-Wno-fatal', '-Wno-DECLFILENAME',
                         '-CFLAGS', '-std=c++17 -O1', rtl, driver]),
              ('run', [work / 'obj/VPvuTop', work / 'actual.csv'])]
    report = {'lane_count': 16, 'firtool_options': extra, 'steps': []}
    for tag, args in stages:
        log = HERE / 'logs' / f'lanes-16-{variant}-{tag}.txt'
        command = list(map(str, args))
        with log.open('x') as output:
            print(shlex.join(command), file=output, flush=True)
            code = subprocess.run(['timeout', '--kill-after=5', '480', *command], cwd=source,
                                  env=env, stdout=output, stderr=subprocess.STDOUT).returncode
        report['steps'].append({'stage': tag, 'command': command, 'exit_code': code,
                                'log': str(log.relative_to(HERE)),
                                'log_sha256': hashlib.sha256(log.read_bytes()).hexdigest()})
        if rtl.exists():
            report['rtl_sha256'] = hashlib.sha256(rtl.read_bytes()).hexdigest()
        (HERE / f'wide-{variant}.json').write_text(json.dumps(report, indent=2) + '\n')
        print(tag, code, flush=True)
        if code:
            return code
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
