#!/usr/bin/env python3
"""Replay the matched endpoint recipe with the opcode constrained at elaboration."""

import argparse
import json
from pathlib import Path
import shlex
import subprocess

from activity import HERE, ROOT, PLATFORM, sha256


PRIOR_REPORT = HERE.parents[1] / 'review_followup_20261203/addmul'
TOOL = HERE.parents[1] / 'review_supplement_20261202/local'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('endpoint', choices=('dfpvu', 'fpnew-retry'))
    parser.add_argument('mode', choices=('add', 'mul', 'addmul'))
    args = parser.parse_args()
    endpoint, mode = args.endpoint, args.mode
    work = HERE / 'local' / 'corrected' / endpoint / mode
    work.mkdir(parents=True, exist_ok=True)
    prefix = HERE / f'corrected-{endpoint}-{mode}'
    wrapper = prefix.with_suffix('.sv')
    original_wrapper = PRIOR_REPORT / f'{endpoint}-wrapper.sv'
    text = original_wrapper.read_text()
    opcode = {"add": "4'd1", "mul": "4'd3", "addmul": "mul ? 4'd3 : 4'd1"}[mode]
    source_selector = "mul ? 4'd3 : 4'd1"
    if text.count(source_selector) != 1:
        raise ValueError('expected one operation selector in the frozen wrapper')
    wrapper.write_text(text.replace(source_selector, opcode))
    stat = prefix.with_suffix('.stat.json')
    script = prefix.with_suffix('.ys')
    original_script = PRIOR_REPORT / f'{endpoint}.ys'
    frozen = original_script.read_text().splitlines()
    # Conventional full Yosys synthesis lowers arithmetic and signed widths before
    # technology mapping, including alumacc, share-free coarse passes and cleanup.
    setup = [frozen[0].replace(str(original_wrapper), str(wrapper)), frozen[1],
             'synth -top BenchAddMul -flatten -noabc -noshare']
    map_start = next(index for index, line in enumerate(frozen) if line.startswith('dfflibmap '))
    setup += frozen[map_start:-2]
    liberty = PLATFORM / 'Nangate45_typ.lib'
    setup.extend([f'tee -o {stat} stat -json -liberty {liberty}',
                  'hilomap -singleton -hicell LOGIC1_X1 Z -locell LOGIC0_X1 Z',
                  'check -mapped -assert',
                  f'write_verilog -noattr -noexpr {work / "netlist.v"}',
                  f'write_json {work / "netlist.json"}'])
    script.write_text('\n'.join(setup) + '\n')
    yosys = TOOL / 'yosys-plugin-enabled/yosys'
    slang = HERE / 'local/slang-corrected/slang.so'
    command = [str(yosys), '-m', str(slang), '-Q', '-T', '-s', str(script)]
    log = work / 'map.log'
    with log.open('w') as output:
        result = subprocess.run(command, cwd=work, stdout=output, stderr=subprocess.STDOUT,
                                timeout=240, check=False)
    sources = [item for item in shlex.split(setup[0]) if item.endswith('.sv')]
    manifest = {'endpoint': endpoint, 'mode': mode, 'command': command,
                'exit_code': result.returncode, 'log_sha256': sha256(log),
                'sha256': {str(path.relative_to(ROOT)): sha256(path) for path in
                           (*map(Path, sources), original_script, original_wrapper,
                            script, liberty, yosys, slang)}}
    prefix.with_suffix('.run.json').write_text(json.dumps(manifest, indent=2) + '\n')
    result.check_returncode()


if __name__ == '__main__':
    main()
