from pathlib import Path
from functools import lru_cache
from collections import defaultdict
import csv,hashlib,json,math
import numpy as np
ROOT=Path('/home/wuxinyu/research/DFPVU');BASE=ROOT/'results/review_supplement_20261202/quire_reference';ACC=BASE.parent/'accuracy';OUT=Path('/tmp/dfpvu-independent-review-20261203')
issues=[];hash_count=0
def sha(p):
 h=hashlib.sha256()
 with Path(p).open('rb') as f:
  for b in iter(lambda:f.read(1<<20),b''):h.update(b)
 return h.hexdigest()
def confirm(v,*why):
 if not v:issues.append(why)
def hc(p,w):
 global hash_count
 confirm(sha(p)==w,'hash',str(p));hash_count+=1
@lru_cache(maxsize=200000)
def decoded(raw,width=32,unit=120):
 if raw==0:return 0
 assert raw != 1<<(width-1)
 negative=raw>>(width-1);mag=(1<<width)-raw if negative else raw
 i=width-2;rb=(mag>>i)&1;run=0
 while i>=0 and ((mag>>i)&1)==rb:run+=1;i-=1
 regime=run-1 if rb else -run;i-=1;exponent=0
 for _ in range(2):exponent=2*exponent+(((mag>>i)&1) if i>=0 else 0);i-=1
 n=i+1 if i>=0 else 0;sig=(1<<n)+(mag&((1<<n)-1));shift=unit+4*regime+exponent-n;assert shift>=0
 value=sig<<shift;return -value if negative else value

def rounded(q):
 if q==0:return 0
 neg=q<0;q=abs(q)
 if q<=decoded(1,32,240):out=1
 elif q>=decoded(0x7fffffff,32,240):out=0x7fffffff
 else:
  lo,hi=1,0x7fffffff
  while hi-lo>1:
   mid=(lo+hi)//2
   if decoded(mid,32,240)<=q:lo=mid
   else:hi=mid
  threshold=decoded(2*lo+1,33,240);out=lo if q<threshold or (q==threshold and lo%2==0) else hi
 return (-out)&0xffffffff if neg else out
manifest=json.loads((BASE/'manifest.json').read_text());verify=json.loads((BASE/'verification.json').read_text())
for field in ('immutable_inputs_sha256','implementation_sha256'):
 for f,h in manifest[field].items():hc(ROOT/f,h)
for f,h in verify['output_sha256'].items():hc(BASE/f,h)
for f,h in json.loads((ACC/'run-provenance.json').read_text())['outputs_sha256'].items():hc(ACC/f,h)
confirm((BASE/'coordinates.csv').read_bytes()==(ACC/'coordinates.csv').read_bytes(),'same coordinate bytes')
old={(r['profile'],r['module'],int(r['sample'])):r for r in csv.DictReader((ACC/'dot-results.csv').open()) if r['format']=='p32_es2_fma'}
rows=list(csv.DictReader((BASE/'dots.csv').open()));index={(r['profile'],r['module'],int(r['sample'])):r for r in rows};confirm(len(rows)==len(index)==len(old)==4608 and index.keys()==old.keys(),'row/coordinate set')
maxprefix=maxproduct=maxsum=0;nsmaller=nequal=nlarger=0;errors=defaultdict(list);ranges=0
kinds=('Q_minus_T','ordered_minus_Q','ideal_minus_Q','ordered_minus_T','ideal_minus_T','ideal_minus_ordered')
for sample in manifest['samples']:
 hc(ROOT/sample['source_sample'],sample['source_sample_sha256']);hc(ROOT/sample['encoded_sample'],sample['encoded_sample_sha256'])
 s=np.load(ROOT/sample['source_sample']);p=np.load(ROOT/sample['encoded_sample']);key=(sample['profile'],sample['module'])
 confirm(np.array_equal(s['input_bits'],p['input_f32_bits']) and np.array_equal(s['weight_bits'],p['weight_f32_bits']) and np.array_equal(s['coordinates'],p['coordinates']),'source/encoded raw identity',key)
 a=p['input_p32_bits'];b=p['weight_p32_bits'];ua={int(v):decoded(int(v)) for v in np.unique(np.concatenate([a.ravel(),b.ravel()]))}
 for i,(ar,br) in enumerate(zip(a,b)):
  row=index[(*key,i)];prior=old[(*key,i)];confirm((int(row['token']),int(row['channel']))==tuple(p['coordinates'][i]),'coordinate',key,i);confirm(row['ordered_p32_hex']==prior['output_bits_hex'],'ordered baseline',key,i)
  t=int(row['T_integer_units_2^-298']);confirm(t==int(prior['reference_integer_units_2^-298']),'T baseline',key,i)
  q=prefix=productmax=0
  for u,v in zip(ar.tolist(),br.tolist()):
   prod=ua[u]*ua[v];q+=prod;prefix=max(prefix,abs(q));productmax=max(productmax,abs(prod))
  confirm(q==int(row['Q_integer_units_2^-240']),'exact Q',key,i);confirm(prefix==int(row['prefix_abs_max_integer_units_2^-240']),'exact prefix',key,i);confirm(productmax==int(row['product_abs_max_integer_units_2^-240']),'exact product',key,i);ranges+=1
  ideal=rounded(q);confirm(ideal==int(row['ideal_p32_hex'],16),'standard U1 rounding',key,i)
  o=decoded(int(row['ordered_p32_hex'],16))<<178;iv=decoded(ideal)<<178;q298=q<<58
  exacts=(q298-t,o-q298,iv-q298,o-t,iv-t,iv-o)
  for name,e in zip(kinds,exacts):
   value=math.ldexp(float(e),-298);confirm(value==float(row[name]),'error',key,i,name);errors[(*key,name)].append((value,math.ldexp(float(t),-298)))
  if abs(iv-t)<abs(o-t):nsmaller+=1
  elif abs(iv-t)>abs(o-t):nlarger+=1
  else:nequal+=1
  maxprefix=max(maxprefix,prefix);maxsum=max(maxsum,abs(q));maxproduct=max(maxproduct,productmax)
 print(*key,'PASS',flush=True)
projection=json.loads((BASE/'per-projection.json').read_text());pooled=json.loads((BASE/'pooled.json').read_text())
for row in projection:
 es=errors[(row['profile'],row['module'],row['error'])];sse=math.fsum(x*x for x,t in es);rsq=math.fsum(t*t for x,t in es)
 confirm(len(es)==row['n']==256 and math.isclose(sse,row['sse'],rel_tol=2e-15) and rsq==row['T_sumsq'] and math.isclose(math.sqrt(sse/rsq),row['nrmse_vs_T'],rel_tol=2e-15) and max(abs(x) for x,t in es)==row['max_abs_error'],'projection aggregate',row['profile'],row['module'],row['error'])
for row in pooled:
 es=[p for p in projection if p['error']==row['error'] and (row['profile']=='ALL' or p['profile']==row['profile'])];sse=math.fsum(p['sse'] for p in es);rsq=math.fsum(p['T_sumsq'] for p in es)
 confirm(sum(p['n'] for p in es)==row['n'] and math.isclose(sse,row['sse'],rel_tol=2e-15) and rsq==row['T_sumsq'] and math.isclose(math.sqrt(sse/rsq),row['nrmse_vs_T'],rel_tol=2e-15) and max(p['max_abs_error'] for p in es)==row['max_abs_error'],'pooled aggregate',row['profile'],row['error'])
for stem,data in [('per-projection',projection),('pooled',pooled)]:confirm(list(csv.DictReader((BASE/(stem+'.csv')).open()))==[{k:str(v) for k,v in r.items()} for r in data],'CSV/JSON',stem)
confirm((maxprefix.bit_length(),maxproduct.bit_length(),maxsum.bit_length())==(verify['max_prefix_magnitude_bits'],verify['max_product_magnitude_bits'],verify['max_sum_magnitude_bits']),'software magnitude ranges')
result={'status':'PASS' if not issues else 'FAIL','hashes_checked':hash_count,'all_exact_Q_and_prefix_and_product_recomputed':ranges,'all_U1_roundings_independently_checked':ranges,'ordered_outputs_match_previous_accuracy':len(rows),'coordinate_set_matches_previous_accuracy':True,'projection_metric_rows':len(projection),'pooled_metric_rows':len(pooled),'ideal_absolute_total_error_smaller':nsmaller,'ideal_absolute_total_error_larger':nlarger,'ideal_absolute_total_error_equal':nequal,'max_prefix_magnitude_bits':maxprefix.bit_length(),'max_product_magnitude_bits':maxproduct.bit_length(),'max_sum_magnitude_bits':maxsum.bit_length(),'max_K':max(x['k'] for x in manifest['samples']),'audit_script_sha256':sha(Path(__file__)),'issues':issues,'metric_comparison_note':'Relative tolerance 2e-15 allows binary64 square/power last-bit differences; all saved exact integers, encoded roundings and per-dot error conversions are compared exactly','scope':'Software ideal exact accumulation only; no model execution, real quire, capacity, PPA or hardware claim'}
(OUT/'quire-independent-audit.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))
