#!/usr/bin/env python3
"""Create paired raw-bit datasets. Record: <28I (112 bytes), lane 0 first.

id,op,seed,active; fp32 a[4],b[4]; p32 a[4],b[4]; fp32 g[4]; p32 g[4].
All real quantities and errors are exact Fraction strings, never host floats.
"""
import csv
from fractions import Fraction
import hashlib
import json
import mmap
from pathlib import Path
import random
import struct

from reference import f32_value, f32_round, f32_op, f32_bisect, p32_value, p32_round, p32_op

SEEDS=(0x43525531,0x43525532,0x43525533)
LENGTHS=(1,2,3,4,5,7,8,15,16,31,32,63,64,127,128,256,1024,4096)


def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        while chunk:=stream.read(1024*1024): h.update(chunk)
    return h.hexdigest()


def main():
    p=Path(__file__).resolve().parent
    r=p.parents[2]
    out=p/'inputs'; out.mkdir(exist_ok=True)
    source_root=r/'results/review_supplement_20261202/accuracy/local/trace-float32'
    sources={}; maps={}; files=[]; datasets=[]; excluded=[]
    meta=(out/'tuples.jsonl').open('w')
    error_file=(out/'errors.csv').open('w')
    errors=csv.writer(error_file,lineterminator='\n')
    errors.writerow(['dataset','row_id','lane','format','a_original','b_original','truth_T',
                     'a_encoded_value','b_encoded_value','encoded_exact_Q','rounded_R',
                     'a_encoding_error','b_encoding_error','input_effect_Q_minus_T',
                     'rounding_R_minus_Q','total_R_minus_T'])

    def raw(path,index):
        key=str(path.relative_to(r))
        if key not in maps:
            f=path.open('rb');files.append(f);maps[key]=mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ)
            sources[key]={'sha256':sha(path),'bytes':path.stat().st_size}
        return struct.unpack_from('<I',maps[key],index*4)[0]

    def dataset(name,scope,op,seed,groups,profile=''):
        records=[];elements=0
        for row_id,values in enumerate(groups,1):
            fa=[];fb=[];pa=[];pb=[];fg=[];pg=[]
            for lane,(a,b,coordinate) in enumerate(values):
                av,bv=f32_value(a),f32_value(b)
                ap,bp=p32_round(av),p32_round(bv)
                fp_g,p_g=f32_op(op,a,b),p32_op(op,ap,bp)
                truth=av+bv if op==1 else av*bv
                # Alternative nearest-representable FP32 algorithm audits packing.
                if truth:
                    assert f32_bisect(truth)==fp_g,(name,row_id,lane)
                encoded_a,encoded_b=p32_value(ap),p32_value(bp)
                p_exact=encoded_a+encoded_b if op==1 else encoded_a*encoded_b
                if scope=='exact':
                    assert encoded_a==av and encoded_b==bv
                    assert p32_value(p_g)==truth and f32_value(fp_g)==truth
                for fmt,A,B,Q,R in [('P32',encoded_a,encoded_b,p_exact,p32_value(p_g)),
                                    ('FP32',av,bv,truth,f32_value(fp_g))]:
                    assert (Q-truth)+(R-Q)==R-truth
                    errors.writerow([name,row_id,lane,fmt,*map(str,(av,bv,truth,A,B,Q,R,A-av,B-bv,Q-truth,R-Q,R-truth))])
                meta.write(json.dumps({'dataset':name,'scope':scope,'profile':profile,
                    'row_id':row_id,'op':op,'seed':seed,'lane':lane,'active':len(values),
                    'fp32_a':f'{a:08x}','fp32_b':f'{b:08x}','p32_a':f'{ap:08x}','p32_b':f'{bp:08x}',
                    'fp32_golden':f'{fp_g:08x}','p32_golden':f'{p_g:08x}','coordinate':coordinate},sort_keys=True)+'\n')
                fa.append(a);fb.append(b);pa.append(ap);pb.append(bp);fg.append(fp_g);pg.append(p_g)
            active=len(values);elements+=active
            arrays=[x+[0]*(4-active) for x in (fa,fb,pa,pb,fg,pg)]
            records.append(struct.pack('<28I',row_id,op,seed,active,*(v for x in arrays for v in x)))
        target=out/(name+'.bin');target.write_bytes(b''.join(records))
        datasets.append({'name':name,'scope':scope,'profile':profile,'op':op,'seed':seed,
                         'requests':len(records),'active_elements':elements,'sha256':sha(target)})

    nonzero=[x for x in range(-127,128) if x]
    for op in (1,3):
        for seed in SEEDS:
            rng=random.Random(seed^op)
            groups=[[(f32_round(Fraction(rng.choice(nonzero))),f32_round(Fraction(rng.choice(nonzero))),
                      {'source':'exact_signed_integer_-127_to_127'}) for _ in range(4)] for _ in range(256)]
            dataset(f'exact-op{op}-{seed:08x}','exact',op,seed,groups)
        for length in LENGTHS:
            values=[]
            anchors=[(-127,127),(127,127),(-127,-127),(1,-1),(1,2),(-3,7),(17,-31),(63,65)]
            for i in range(length):
                a,b=anchors[i%len(anchors)]
                values.append((f32_round(Fraction(a)),f32_round(Fraction(b)),{'source':'directed_exact_tail','element_index':i}))
            dataset(f'tail-op{op}-n{length}','exact',op,0,[values[i:i+4] for i in range(0,length,4)])

    for profile in ('qwen3-0.6b','gemma3-1b','phi4-mini'):
        root=source_root/profile
        metadata=json.loads((root/'metadata.json').read_text())
        provenance=json.loads((root/'reference-provenance.json').read_text())
        for filename in ('metadata.json','reference-provenance.json'):
            sources[str((root/filename).relative_to(r))]={'sha256':sha(root/filename),'bytes':(root/filename).stat().st_size}
        assert provenance['storage_dtype']=='float32-le',provenance['storage_dtype']
        for op in (1,3):
            for seed in SEEDS:
                rng=random.Random(seed^op);groups=[];candidate=0
                while len(groups)<256:
                    group=[]
                    for lane in range(4):
                        if op==1:
                            entry=rng.choice(metadata['add_operations'])
                            shape=entry['shape'];index=rng.randrange(shape[0]*shape[1]);prefix=entry['artifact_prefix']
                            af,bf=root/(prefix+'.lhs.f32'),root/(prefix+'.rhs.f32')
                            ai=bi=index
                            coord={'kind':'captured_add','module':entry['name'],'a_index':ai,'b_index':bi,
                                   'a_coords':[index//shape[1],index%shape[1]],'b_coords':[index//shape[1],index%shape[1]]}
                        else:
                            entry=rng.choice(metadata['modules']);ish,wsh=entry['input_shape'],entry['weight_shape']
                            token,output,k=rng.randrange(ish[0]),rng.randrange(wsh[0]),rng.randrange(ish[1])
                            prefix=entry['artifact_prefix'];af,bf=root/(prefix+'.input.f32'),root/(prefix+'.weight.f32')
                            ai,bi=token*ish[1]+k,output*wsh[1]+k
                            coord={'kind':'captured_linear_product','module':entry['name'],'a_index':ai,'b_index':bi,
                                   'a_coords':[token,k],'b_coords':[output,k]}
                        a,b=raw(af,ai),raw(bf,bi)
                        coord.update(a_file=str(af.relative_to(r)),b_file=str(bf.relative_to(r)))
                        try:
                            av,bv=f32_value(a),f32_value(b)
                            f32_value(f32_op(op,a,b))
                        except ValueError as error:
                            excluded.append({'profile':profile,'op':op,'seed':seed,'candidate':candidate,
                                             'a':f'{a:08x}','b':f'{b:08x}','coordinate':coord,'reason':str(error)})
                            break
                        group.append((a,b,coord))
                    if len(group)==4:groups.append(group)
                    candidate+=1
                dataset(f'trace-{profile}-op{op}-{seed:08x}','trace',op,seed,groups,profile)
    meta.close();error_file.close()
    (out/'datasets.json').write_text(json.dumps(datasets,indent=2)+'\n')
    (out/'source-files.json').write_text(json.dumps(sources,indent=2)+'\n')
    (out/'excluded.jsonl').write_text(''.join(json.dumps(x,sort_keys=True)+'\n' for x in excluded))
    record={'datasets':len(datasets),'active_elements':sum(x['active_elements'] for x in datasets),
            'requests':sum(x['requests'] for x in datasets),'seeds':list(SEEDS),'lengths':list(LENGTHS),
            'trace_requests_per_seed_op_profile':256,'exact_random_requests_per_seed_op':256,
            'exclusions':len(excluded),'encoding':'<28I,112 bytes; id/op/seed/active; f32 a/b; p32 a/b; f32 golden;p32 golden',
            'provenance':'actual float32 snapshots, not default-dtype exports and not complete inference'}
    (out/'generation.json').write_text(json.dumps(record,indent=2)+'\n')
    for memory in maps.values():memory.close()
    for f in files:f.close()
    print(json.dumps(record,sort_keys=True))


if __name__=='__main__':
    main()
