#!/usr/bin/env python3
"""Reproduce: python3 <this-file> --rebuild --regenerate. Expected runtime <10 min."""
import argparse
import csv
from collections import defaultdict
from datetime import datetime,timezone
from decimal import Decimal,localcontext
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time


def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        while block:=f.read(1024*1024): h.update(block)
    return h.hexdigest()


def decimal(value):
    with localcontext() as context:
        context.prec=14
        return str(Decimal(value.numerator)/Decimal(value.denominator))


def main():
    p=Path(__file__).resolve().parent;r=p.parents[2]
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rebuild',action='store_true')
    parser.add_argument('--regenerate',action='store_true')
    args=parser.parse_args()
    for directory in ('local','stdout','events'): (p/directory).mkdir(exist_ok=True)
    commands=[];start=time.monotonic();deadline=start+600
    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1')
    def run(name,command,limit=60):
        remaining=deadline-time.monotonic()
        if remaining<=0:raise TimeoutError('total run budget reached')
        with (p/'stdout'/f'{name}.txt').open('w') as out:
            out.write('$ '+shlex.join(map(str,command))+'\n');out.flush()
            result=subprocess.run(list(map(str,command)),cwd=r,env=env,stdout=out,
                                  stderr=subprocess.STDOUT,timeout=min(limit,remaining))
            out.write(f'\nexit_code={result.returncode}\n')
        commands.append({'name':name,'argv':list(map(str,command)),'cwd':str(r),'exit_code':result.returncode,'timeout_seconds':limit})
        return result.returncode

    manifest={'started_utc':datetime.now(timezone.utc).isoformat(),
              'purpose':'cross-format arithmetic-unit observation; per-format independent correctness',
              'old_native_fp32_gate':'G0_FAIL unchanged; not part of this experiment',
              'boundaries':{'DFPVU':'frozen raw P32/es2 op1/op3 four lanes',
                            'FPnew32x4':'RV32F scalar x4, ADDMUL PARALLEL, four DISTRIBUTED regs; one input slot and eight-entry tagged result ring'},
              'forbidden_claims':['Ara full processor/kernel speedup','bit-identical arithmetic','native DFPVU FP32','iso-resource','frequency','power','energy'],
              'tool_compatibility':'unmodified FPnew disjoint array index0 continuous and index1..N sequential assignments require -Wno-BLKANDNBLK with Verilator5.028; initial lint failure preserved',
              'dependency_revisions':json.loads((r/'results/review_supplement_20261202/ara-dependencies.json').read_text()),
              'command_budget_seconds':600,'child_timeouts':{'generation':180,'build':300,'oracle':120,'native_case':20}}
    boost_header=r.parent/'software/mamba/envs/ordeps/include/boost/version.hpp'
    verilator_bin=r.parent/'software/verilator_src/bin/verilator_bin'
    manifest['tools']={'python':sys.version,
        'compiler':subprocess.check_output(['c++','--version'],text=True,timeout=10).splitlines()[0],
        'boost_version_header_sha256':sha(boost_header),
        'boost_version_definition':[line for line in boost_header.read_text().splitlines() if line.startswith('#define BOOST_LIB_VERSION')],
        'native_verilator_bin_sha256':sha(verilator_bin)}
    if run('oracle-fixtures',[sys.executable,'-m','unittest','discover','-s',p,'-p','test_reference.py']):return 2
    if args.regenerate or not (p/'inputs/datasets.json').exists():
        if run('generate',[sys.executable,p/'generate.py'],180):return 2
    datasets=json.loads((p/'inputs/datasets.json').read_text())
    for d in datasets:assert sha(p/'inputs'/(d['name']+'.bin'))==d['sha256']
    compiler=['c++','-std=c++17','-O2','-I'+str(r.parent/'software/mamba/envs/ordeps/include'),p/'check_p32.cpp','-o',p/'local/check_p32']
    if run('build-oracle',compiler,60):return 2
    if run('crosscheck-p32',[p/'local/check_p32',*[p/'inputs'/(d['name']+'.bin') for d in datasets]],120):return 2
    for boundary,top in (('dfpvu','PvuTop'),('fpnew','FPnew32x4')):
        if args.rebuild or not (p/'local'/boundary/('V'+top)).exists():
            if run('build-'+boundary+'-launcher',[sys.executable,p/'build.py',boundary],300):return 2
        b=json.loads((p/f'build-{boundary}.json').read_text())
        assert sha(p/'local'/boundary/('V'+top))==b['executable_sha256']
        for filename,expected in b['source_sha256'].items():assert sha(r/filename)==expected,filename
        for filename,expected in b.get('include_sha256',{}).items():assert sha(r/filename)==expected,filename
        manifest['build_'+boundary]=b
    results=[]
    for index,d in enumerate(datasets):
        for mode in ('sat','gap','stall','random'):
            for boundary,top in (('dfpvu','PvuTop'),('fpnew','FPnew32x4')):
                name=d['name']+'-'+mode+'-'+boundary
                code=run(name,[p/'local'/boundary/('V'+top),p/'inputs'/(d['name']+'.bin'),p/'events'/name,mode],20)
                summary=json.loads((p/'events'/(name+'-summary.json')).read_text())
                assert code==summary['exit_code']
                results.append({**d,**summary,'boundary':boundary,'name':name,
                                'scope_key':f"{d['scope']}:{d['profile']}:{d['op']}"})
        if index%10==0:print(f'{index+1}/{len(datasets)} datasets run; native failures={sum(x["exit_code"]!=0 for x in results)}',flush=True)
    gates=defaultdict(lambda:True)
    for x in results:gates[x['scope_key']] &= x['exit_code']==0
    for x in results:
        x['admitted']=gates[x['scope_key']]
        x['elements_per_cycle']=decimal(Fraction(x['active_elements'],x['diagnostic_cycles'])) if x['admitted'] else ''
    (p/'summary.json').write_text(json.dumps(results,indent=2)+'\n')
    fields=['name','scope','profile','op','seed','boundary','mode','requests','active_elements',
            'accepted','retired','mismatches','protocol_errors','admitted','diagnostic_cycles',
            'elements_per_cycle','first_latency_edges','input_stall_cycles','sink_stall_cycles',
            'source_gap_cycles','output_idle_cycles','exit_code','sha256']
    with (p/'summary.csv').open('w') as out:
        writer=csv.DictWriter(out,fieldnames=fields,extrasaction='ignore',lineterminator='\n');writer.writeheader();writer.writerows(results)
    # Error statistics are admitted only where both native DUTs passed all calendars.
    statistics={};dataset_map={d['name']:d for d in datasets}
    with (p/'inputs/errors.csv').open() as stream:
        for e in csv.DictReader(stream):
            d=dataset_map[e['dataset']];key=(d['scope'],d['profile'],d['op'],e['format'])
            if key not in statistics:statistics[key]={'count':0,'sums':[Fraction(0)]*5,'max_total':Fraction(0)}
            s=statistics[key];s['count']+=1
            values=[abs(Fraction(e[k])) for k in ('a_encoding_error','b_encoding_error','input_effect_Q_minus_T','rounding_R_minus_Q','total_R_minus_T')]
            s['sums']=[a+b for a,b in zip(s['sums'],values)];s['max_total']=max(s['max_total'],values[-1])
    quality=[]
    for (scope,profile,op,fmt),s in statistics.items():
        quality.append({'scope':scope,'profile':profile,'op':op,'format':fmt,'count':s['count'],
            'native_scope_passed':gates[f'{scope}:{profile}:{op}'],
            **{name:decimal(value/s['count']) for name,value in zip(('mean_abs_a_encoding_error','mean_abs_b_encoding_error','mean_abs_input_effect','mean_abs_rounding_error','mean_abs_total_error'),s['sums'])},
            'max_abs_total_error':decimal(s['max_total'])})
    (p/'error-summary.json').write_text(json.dumps(quality,indent=2)+'\n')
    manifest.update(completed_utc=datetime.now(timezone.utc).isoformat(),elapsed_seconds=time.monotonic()-start,
                    status='PASS_SCOPED_CROSS_FORMAT' if all(gates.values()) else 'FAIL_SCOPED_CROSS_FORMAT',
                    scope_gates=dict(gates),native_runs=len(results),datasets=len(datasets),
                    mismatches=sum(x['mismatches'] for x in results),protocol_errors=sum(x['protocol_errors'] for x in results),
                    source_sha256={str(f.relative_to(r)):sha(f) for f in sorted(p.iterdir()) if f.suffix in ('.py','.cpp','.sv','.md')},
                    input_sha256={str(f.relative_to(r)):sha(f) for f in sorted((p/'inputs').iterdir()) if f.is_file()})
    (p/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    (p/'commands.json').write_text(json.dumps(commands,indent=2)+'\n')
    print(json.dumps({k:manifest[k] for k in ('status','native_runs','datasets','mismatches','protocol_errors','elapsed_seconds')},indent=2))
    return 0 if all(gates.values()) else 1


if __name__=='__main__':
    sys.exit(main())
