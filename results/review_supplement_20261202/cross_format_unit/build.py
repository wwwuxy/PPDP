#!/usr/bin/env python3
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    p=Path(__file__).resolve().parent
    r=p.parents[2]
    parser=argparse.ArgumentParser()
    parser.add_argument('boundary',choices=['dfpvu','fpnew'])
    args=parser.parse_args()
    (p/'local').mkdir(exist_ok=True)
    (p/'stdout').mkdir(exist_ok=True)
    v=r.parent/'software/verilator_src/bin/verilator'
    deps=r/'results/review_supplement_20261202/local/ara/hardware/deps'
    if args.boundary=='dfpvu':
        original=r/'results/review_supplement_20261202/local/verified/vsrc/PvuTop.sv'
        frozen=p/'local/PvuTop.sv'
        shutil.copyfile(original,frozen)
        assert sha(frozen)=='be51845931df14f5d7c06d5a1d1b59cfda223ed1fa80fe386a95eaaf3758db51'
        sources=[frozen]
        top='PvuTop'
        flags=[]
        defines=''
    else:
        sources=[deps/'common_cells/src'/n for n in ('cf_math_pkg.sv','lzc.sv','rr_arb_tree.sv')]
        sources += [deps/'fpnew/src'/n for n in ('fpnew_pkg.sv','lfsr_sr.sv','fpnew_classifier.sv',
                    'fpnew_rounding.sv','fpnew_fma.sv','fpnew_opgroup_fmt_slice.sv',
                    'fpnew_opgroup_block.sv','fpnew_top.sv')]
        sources += [p/'fpnew32x4.sv']
        (p/'fpnew-sources.f').write_text('\n'.join(map(str,sources))+'\n')
        top='FPnew32x4'
        flags=['-Wno-BLKANDNBLK','-I'+str(deps/'common_cells/include')]
        defines=' -DCROSS_FPNEW'
    sources += [p/'main_unit.cpp']
    command=[str(v),'--cc','--exe','--build','--assert','--top-module',top,
             '--Mdir',str(p/'local'/args.boundary),'-j','2','-Wno-fatal',
             '-Wno-UNOPTFLAT','-CFLAGS','-std=c++17 -O2'+defines,*flags,*map(str,sources)]
    record={'boundary':args.boundary,'command':command,'cwd':str(r),
            'VERILATOR_ROOT':str(v.parent.parent),'timeout_seconds':600,
            'source_sha256':{str(x.relative_to(r)):sha(x) for x in sources},
            'verilator':subprocess.check_output([str(v),'--version'],text=True,env=dict(os.environ,VERILATOR_ROOT=str(v.parent.parent))).strip()}
    record['include_sha256']={str(x.relative_to(r)):sha(x) for x in sorted((deps/'common_cells/include').rglob('*.svh'))} if args.boundary=='fpnew' else {}
    print(shlex.join(command),flush=True)
    with (p/'stdout'/f'build-{args.boundary}.txt').open('w') as out:
        out.write('$ '+shlex.join(command)+'\n');out.flush()
        result=subprocess.run(command,cwd=r,env=dict(os.environ,VERILATOR_ROOT=str(v.parent.parent)),
                              stdout=out,stderr=subprocess.STDOUT,timeout=600)
        out.write(f'\nexit_code={result.returncode}\n')
    record['exit_code']=result.returncode
    exe=p/'local'/args.boundary/('V'+top)
    if result.returncode==0: record['executable_sha256']=sha(exe)
    (p/f'build-{args.boundary}.json').write_text(json.dumps(record,indent=2)+'\n')
    print(args.boundary,'exit',result.returncode,flush=True)
    return result.returncode


if __name__=='__main__':
    sys.exit(main())
