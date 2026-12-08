#!/usr/bin/env python3
"""Build the pinned frontend with the valid unsigned product-width bound."""

import json
import shlex
import subprocess

from activity import HERE, sha256


def main():
    original = HERE.parents[1] / 'review_supplement_20261202/local/yosys-slang'
    work = HERE / 'local' / 'slang-corrected'
    work.mkdir(parents=True, exist_ok=True)
    source = original / 'src/builder.cc'
    corrected = work / source.name
    old = 'msb_zeroes = std::max(0, y_width - (as + bs - 1));'
    new = 'msb_zeroes = std::max(0, y_width - (as + bs));'
    text = source.read_text()
    if text.count(old) != 1:
        raise ValueError('expected one faulty unsigned multiply width calculation')
    corrected.write_text(text.replace(old, new))
    src_build = original / 'build/src'
    object_dir = src_build / 'CMakeFiles/yosys-slang.dir'
    flags = {}
    for line in (object_dir / 'flags.make').read_text().splitlines():
        if line.startswith('CXX_'):
            key, value = line.split('=', 1)
            flags[key.strip()] = shlex.split(value)
    compiler = ['/usr/bin/c++', *flags['CXX_DEFINES'], *flags['CXX_INCLUDES'], *flags['CXX_FLAGS'],
                '-I', str(original / 'src'), '-c', str(corrected), '-o', str(work / 'builder.cc.o')]
    link = shlex.split((object_dir / 'link.txt').read_text())
    link[link.index('-o') + 1] = str(work / 'slang.so')
    link[link.index('CMakeFiles/yosys-slang.dir/builder.cc.o')] = str(work / 'builder.cc.o')
    subprocess.run(compiler, check=True, timeout=120)
    subprocess.run(link, cwd=src_build, check=True, timeout=120)
    manifest = {'changed_line': [old, new], 'compile_command': compiler, 'link_command': link,
                'link_cwd': str(src_build), 'sha256': {str(path): sha256(path) for path in
                                (source, corrected, original / 'build/slang.so', work / 'slang.so')}}
    (HERE / 'slang-correction.json').write_text(json.dumps(manifest, indent=2) + '\n')


if __name__ == '__main__':
    main()
