#!/usr/bin/env python3
"""Same-input ideal exact-accumulation software reference; see protocol.md."""
from __future__ import annotations
import csv
import ctypes as ct
import hashlib
import json
import math
import subprocess
import sys
import time
from collections import defaultdict
from fractions import Fraction
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ACCURACY = HERE.parent / "accuracy"
ROOT = HERE.parents[2]
sys.path.insert(0, str(ACCURACY))
from run_accuracy import Kernel

KINDS = ("Q_minus_T", "ordered_minus_Q", "ideal_minus_Q",
         "ordered_minus_T", "ideal_minus_T", "ideal_minus_ordered")


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda:f.read(1<<20), b""): h.update(block)
    return h.hexdigest()


def write_json(path, obj):
    path.write_text(json.dumps(obj,indent=2,sort_keys=True,allow_nan=False)+"\n")


def components(raw, width=32):
    if raw == 0: return 0,0
    negative = raw >> (width-1)
    mag = (1 << width)-raw if negative else raw
    text = f"{mag:0{width}b}"[1:]
    count = len(text)-len(text.lstrip(text[0]))
    regime = count-1 if text[0] == "1" else -count
    tail = text[count+1:]
    exponent = int((tail[:2]+"00")[:2],2)
    frac = tail[2:]
    sig = (1 << len(frac))+(int(frac,2) if frac else 0)
    return (-sig if negative else sig), 4*regime+exponent-len(frac)


def units(raw, unit=120, width=32):
    sig, exp = components(int(raw),width)
    assert exp+unit >= 0
    return sig << (exp+unit)


def fraction_value(raw, width=32):
    sig,exp = components(int(raw),width)
    return Fraction(sig << exp) if exp >= 0 else Fraction(sig,1 << -exp)


def fraction_round(value):
    """Independent Fraction/virtual-U1 rounding, no integer-helper calls."""
    if not value: return 0
    negative = value < 0
    value = abs(value)
    if value <= fraction_value(1): rounded=1
    elif value >= fraction_value(0x7fffffff): rounded=0x7fffffff
    else:
        lo,hi=1,0x7fffffff
        while hi-lo > 1:
            mid=(lo+hi)//2
            if fraction_value(mid) <= value: lo=mid
            else: hi=mid
        threshold=fraction_value(lo*2+1,33)
        rounded=lo if value < threshold or (value == threshold and lo%2 == 0) else hi
    return ((1<<32)-rounded) if negative else rounded


def f32_units(raw):
    raw=int(raw); exp=(raw>>23)&255; frac=raw&0x7fffff
    assert exp != 255
    value=((frac|0x800000) << (exp-1)) if exp else frac
    return -value if raw>>31 else value


def build():
    local=HERE/"local"
    local.mkdir(exist_ok=True)
    command=["g++","-std=c++17","-O2","-fPIC","-shared",
             "-I/home/wuxinyu/research/software/mamba/envs/ordeps/include",
             "-I"+str(HERE.parent/"local/SoftPosit-rne-corrected/source/include"),
             str(HERE/"integer_helper.cpp"),str(ACCURACY/"local/build/libsoftposit-accuracy.a"),
             "-o",str(local/"integer-helper.so")]
    with (HERE/"build.log").open("w") as log:
        print("$ "+" ".join(command),file=log,flush=True)
        subprocess.run(command,check=True,stdout=log,stderr=subprocess.STDOUT)
    helper=ct.CDLL(str(local/"integer-helper.so"))
    helper.encode_f32_integer_reference.argtypes=[ct.c_void_p,ct.c_void_p,ct.c_size_t]
    helper.round_integer_reference.argtypes=[ct.c_char_p,ct.c_bool]
    helper.round_integer_reference.restype=ct.c_uint32
    return helper


def round_helper(helper, exact):
    # This checks the adapter's software integer storage; it is no quire claim.
    assert abs(exact).bit_length() < 512
    return int(helper.round_integer_reference(hex(abs(exact)).encode(),exact<0))


def fixtures(helper):
    records=[]
    # Hand literal sums of already encoded P32 inputs, including cancellation.
    literal=[("one_times_one",[0x40000000],[0x40000000],1,0x40000000),
             ("two_units",[0x40000000,0x40000000],[0x40000000,0x40000000],2,0x48000000),
             ("signed_cancel",[0x40000000,0xc0000000],[0x40000000,0x40000000],0,0),
             ("negative_two",[0xc0000000,0xc0000000],[0x40000000,0x40000000],-2,0xb8000000),
             ("min_product_clamp",[1],[1],Fraction(1,1<<240),1)]
    for name,a,b,expected,expected_bits in literal:
        exact=sum((fraction_value(x)*fraction_value(y) for x,y in zip(a,b)),Fraction())
        assert exact == expected
        integer=exact*(1<<240)
        assert integer.denominator == 1
        actual=round_helper(helper,integer.numerator)
        assert actual == expected_bits == fraction_round(exact)
        records.append({"name":name,"a_hex":[f"{x:08x}" for x in a],
                        "b_hex":[f"{x:08x}" for x in b],
                        "Q_numerator":str(exact.numerator),"Q_denominator":str(exact.denominator),
                        "rounded_hex":f"{actual:08x}"})
    # Even/odd ties, positive/negative, ordinary and exponent-truncation boundaries.
    for lower in (1,2,0x3fffffff,0x40000000,0x40000001,0x7ffffffd,0x7ffffffe):
        threshold=fraction_value((lower<<1)|1,33)
        middle=threshold*(1<<240)
        assert middle.denominator == 1
        for delta in (-1,0,1):
            for sign in (-1,1):
                integer=sign*(middle.numerator+delta)
                value=Fraction(integer,1<<240)
                actual=round_helper(helper,integer)
                assert actual == fraction_round(value)
                if delta == 0:
                    tie=lower if lower%2 == 0 else lower+1
                    assert actual == ((1<<32)-tie if sign<0 else tie)
                records.append({"name":f"U1_lower_{lower:08x}_delta_{delta}_sign_{sign}",
                                "Q_integer_units_2^-240":str(integer),"rounded_hex":f"{actual:08x}"})
    for integer in (0,1,-1,1<<500,-(1<<500)):
        assert round_helper(helper,integer) == fraction_round(Fraction(integer,1<<240))
    write_json(HERE/"fixtures.json",records)
    return len(records)+5


def main():
    started=time.time()
    helper=build(); fixture_n=fixtures(helper); kernel=Kernel()
    srcmanifest=json.loads((ACCURACY/"input-manifest.json").read_text())
    oldrows={}
    with (ACCURACY/"dot-results.csv").open() as f:
        for r in csv.DictReader(f):
            if r["format"] == "p32_es2_fma":
                oldrows[(r["profile"],r["module"],int(r["sample"]))]=r
    immutable=[ACCURACY/"dot-results.csv",ACCURACY/"coordinates.csv",
               ACCURACY/"input-manifest.json",ACCURACY/"per-projection.csv",
               ACCURACY/"pooled.csv",ACCURACY/"accuracy_kernel.cpp",
               ACCURACY/"run_accuracy.py",ACCURACY/"local/build/libaccuracy.so",
               ACCURACY/"local/build/libsoftposit-accuracy.a",
               ROOT/"tools/validate_p32_fma_reference.cpp"]
    hashes={str(p.relative_to(ROOT)):sha(p) for p in immutable}
    (HERE/"coordinates.csv").write_bytes((ACCURACY/"coordinates.csv").read_bytes())
    records=[]; summaries=[]; manifest=[]
    encoded_checked=0; ordered_checked=0; fraction_dots=0
    max_prefix=0; max_product=0; max_sum=0
    for profile,info in srcmanifest.items():
        for mod in info["calibration"]:
            name=mod["module"]; samplepath=ROOT/mod["sample_file"]
            assert sha(samplepath) == mod["sample_sha256"]
            hashes[str(samplepath.relative_to(ROOT))]=sha(samplepath)
            z=np.load(samplepath)
            a,b=z["input_bits"],z["weight_bits"]
            coords=z["coordinates"]
            pa,pb=kernel.encode(a),kernel.encode(b)
            for raw,encoded in ((a,pa),(b,pb)):
                unique,inverse=np.unique(raw,return_inverse=True)
                exact=np.empty_like(unique)
                helper.encode_f32_integer_reference(unique.ctypes.data,exact.ctypes.data,len(unique))
                assert np.array_equal(exact[inverse].reshape(raw.shape),encoded)
                encoded_checked+=raw.size
            ordered_raw=np.empty(len(a),np.uint32); ordered_values=np.empty(len(a),np.float64)
            kernel.lib.dot_p32(pa.ctypes.data,pb.ctypes.data,ordered_raw.ctypes.data,
                              ordered_values.ctypes.data,*a.shape)
            encodedpath=HERE/"local"/(profile+"_"+name.replace('.','_')+".npz")
            np.savez_compressed(encodedpath,input_f32_bits=a,weight_f32_bits=b,
                                input_p32_bits=pa,weight_p32_bits=pb,coordinates=coords)
            manifest.append({"profile":profile,"module":name,"n":len(a),"k":a.shape[1],
                             "source_compute_dtypes":info["actual_dtypes"][name],
                             "source_sample":str(samplepath.relative_to(ROOT)),
                             "source_sample_sha256":sha(samplepath),
                             "encoded_sample":str(encodedpath.relative_to(ROOT)),
                             "encoded_sample_sha256":sha(encodedpath)})
            pmap={int(raw):units(raw) for raw in np.unique(np.concatenate([pa.ravel(),pb.ravel()]))}
            fmap={int(raw):f32_units(raw) for raw in np.unique(np.concatenate([a.ravel(),b.ravel()]))}
            module_rows=[]
            for i,(ar,br,par,pbr) in enumerate(zip(a,b,pa,pb)):
                old=oldrows[(profile,name,i)]
                assert tuple(coords[i]) == (int(old["token"]),int(old["channel"]))
                assert int(ordered_raw[i]) == int(old["output_bits_hex"],16)
                ordered_checked+=1
                t=sum(fmap[x]*fmap[y] for x,y in zip(ar.tolist(),br.tolist()))
                assert t == int(old["reference_integer_units_2^-298"])
                q=0; prefix=0; productmax=0
                for x,y in zip(par.tolist(),pbr.tolist()):
                    product=pmap[x]*pmap[y]
                    q+=product; prefix=max(prefix,abs(q)); productmax=max(productmax,abs(product))
                ideal=round_helper(helper,q)
                if i in (0,128,255):
                    fq=sum((fraction_value(x)*fraction_value(y) for x,y in zip(par.tolist(),pbr.tolist())),Fraction())
                    assert fq == Fraction(q,1<<240)
                    assert ideal == fraction_round(fq)
                    fraction_dots+=1
                o=units(int(ordered_raw[i]),298); iv=units(ideal,298); q298=q<<58
                errors=(q298-t,o-q298,iv-q298,o-t,iv-t,iv-o)
                row={"profile":profile,"module":name,"sample":i,
                     "token":int(coords[i,0]),"channel":int(coords[i,1]),"k":a.shape[1],
                     "T_integer_units_2^-298":str(t),"Q_integer_units_2^-240":str(q),
                     "ordered_p32_hex":f"{int(ordered_raw[i]):08x}","ideal_p32_hex":f"{ideal:08x}",
                     "ordered_equals_ideal":int(int(ordered_raw[i])==ideal),
                     "prefix_abs_max_integer_units_2^-240":str(prefix),
                     "product_abs_max_integer_units_2^-240":str(productmax),
                     "Q_magnitude_bits":abs(q).bit_length(),"prefix_magnitude_bits":prefix.bit_length(),
                     "T":math.ldexp(float(t),-298),
                     **{key:math.ldexp(float(e),-298) for key,e in zip(KINDS,errors)}}
                records.append(row); module_rows.append(row)
                max_prefix=max(max_prefix,prefix);max_product=max(max_product,productmax);max_sum=max(max_sum,abs(q))
            for kind in KINDS:
                sse=math.fsum(r[kind]**2 for r in module_rows)
                refsq=math.fsum(r["T"]**2 for r in module_rows)
                summaries.append({"profile":profile,"module":name,"error":kind,"n":len(a),
                                  "sse":sse,"T_sumsq":refsq,"nrmse_vs_T":math.sqrt(sse/refsq),
                                  "max_abs_error":max(abs(r[kind]) for r in module_rows),
                                  "ordered_equals_ideal_n":sum(r["ordered_equals_ideal"] for r in module_rows)})
            print(profile,name,"N=",len(a),"K=",a.shape[1],"complete",flush=True)
    assert len(records)==4608 and len(oldrows)==4608
    for filename,expected in hashes.items(): assert sha(ROOT/filename)==expected,filename
    for filename,rows in (("dots.csv",records),("per-projection.csv",summaries)):
        with (HERE/filename).open("w",newline="") as f:
            w=csv.DictWriter(f,fieldnames=rows[0].keys());w.writeheader();w.writerows(rows)
    pooled=[]
    for profile in (*srcmanifest.keys(),"ALL"):
        for kind in KINDS:
            selected=[r for r in summaries if r["error"]==kind and (profile=="ALL" or r["profile"]==profile)]
            sse=math.fsum(r["sse"] for r in selected); refsq=math.fsum(r["T_sumsq"] for r in selected)
            pooled.append({"profile":profile,"error":kind,"n":sum(r["n"] for r in selected),
                           "sse":sse,"T_sumsq":refsq,"nrmse_vs_T":math.sqrt(sse/refsq),
                           "max_abs_error":max(r["max_abs_error"] for r in selected),
                           "ordered_equals_ideal_n":sum(r["ordered_equals_ideal_n"] for r in selected)})
    with (HERE/"pooled.csv").open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=pooled[0].keys());w.writeheader();w.writerows(pooled)
    write_json(HERE/"per-projection.json",summaries);write_json(HERE/"pooled.json",pooled)
    own=[HERE/"run_reference.py",HERE/"integer_helper.cpp",HERE/"local/integer-helper.so",HERE/"protocol.md"]
    write_json(HERE/"manifest.json",{"immutable_inputs_sha256":hashes,"samples":manifest,
               "implementation_sha256":{str(p.relative_to(ROOT)):sha(p) for p in own},
               "coordinate_seed_file":str((ACCURACY/"coordinates.csv").relative_to(ROOT)),
               "reference":"ideal exact-accumulation software reference; no hardware quire claim"})
    write_json(HERE/"verification.json",{"status":"PASS","dots":len(records),"projections":len(manifest),
               "input_encoded_occurrences_compared_bits":encoded_checked,"ordered_outputs_compared_bits":ordered_checked,
               "exact_T_recomputed":len(records),"single_round_outputs_integer_oracle_checked":len(records),
               "Fraction_Q_and_rounding_dot_checks":fraction_dots,"literal_and_RNE_fixture_checks":fixture_n,
               "immutable_input_hashes_rechecked":len(hashes),"source_accuracy_unmodified":True,
               "max_prefix_abs_units_2^-240":str(max_prefix),"max_prefix_magnitude_bits":max_prefix.bit_length(),
               "max_sum_abs_units_2^-240":str(max_sum),"max_sum_magnitude_bits":max_sum.bit_length(),
               "max_product_abs_units_2^-240":str(max_product),"max_product_magnitude_bits":max_product.bit_length(),
               "max_K":max(r["k"] for r in manifest),"elapsed_seconds":time.time()-started,
               "hardware_capacity_claim":False,
               "output_sha256":{name:sha(HERE/name) for name in ("coordinates.csv","dots.csv","pooled.csv","per-projection.csv","fixtures.json")}})
    print(json.dumps(json.loads((HERE/"verification.json").read_text()),indent=2),flush=True)


if __name__=="__main__": main()
