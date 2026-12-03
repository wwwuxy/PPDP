from pathlib import Path
from functools import lru_cache
from collections import Counter
import csv,ctypes,hashlib,json,math,random,sys
import numpy as np
BASE=Path('/home/wuxinyu/research/DFPVU/results/review_supplement_20261202/accuracy')
ROOT=BASE.parents[2]
OUT=Path('/tmp/dfpvu-independent-review-20261203')
manifest=json.loads((BASE/'input-manifest.json').read_text())
rows=list(csv.DictReader((BASE/'dot-results.csv').open()))
lookup={(r['profile'],r['module'],int(r['sample']),r['format']):r for r in rows}
coords=list(csv.DictReader((BASE/'coordinates.csv').open()))
lib=ctypes.CDLL(str(OUT/'accuracy-independent-dot-oracle.so'))
lib.review_dot_p32.argtypes=[ctypes.c_void_p]*3+[ctypes.c_size_t]*2
@lru_cache(maxsize=100000)
def source_units(raw):
 value=np.array([raw],np.uint32).view(np.float32)[0]
 num,den=float(value).as_integer_ratio()
 return (num<<149)//den

def round_shift(number,shift):
 if shift<=0:return number<<(-shift)
 quo,rem=divmod(number,1<<shift)
 halfway=1<<(shift-1)
 return quo+int(rem>halfway or (rem==halfway and quo%2))

def binary32_from_grid(signed):
 if not signed:return 0
 sign=0x80000000 if signed<0 else 0
 number=abs(signed);exponent=number.bit_length()-1-298
 if exponent<-126:return sign|round_shift(number,149)
 sig=round_shift(number,exponent+275)
 if sig>=1<<24:sig>>=1;exponent+=1
 if exponent>127:return sign|0x7f800000
 return sign|((exponent+127)<<23)|(sig&0x7fffff)

@lru_cache(maxsize=100000)
def narrow(raw,expbits,fracbits):
 units=source_units(raw)
 if not units:return raw
 sign=0x80000000 if units<0 else 0
 number=abs(units);exponent=number.bit_length()-1-149
 maxexp=(1<<(expbits-1))-1;minexp=1-maxexp
 shift=149+max(exponent,minexp)-fracbits
 decoded=round_shift(number,shift)<<shift
 if decoded and decoded.bit_length()-1-149>maxexp:return sign|0x7f800000
 return binary32_from_grid((-decoded if sign else decoded)<<149)

counts=Counter();selected=(7,113,239)
for profile,info in manifest.items():
 for calibration in info['calibration']:
  name=calibration['module'];mod=next(m for m in info['metadata']['modules'] if m['name']==name)
  td=ROOT/info['trace_root'];prefix=mod['artifact_prefix']
  x=np.memmap(td/(prefix+'.input.f32'),dtype='<f4',mode='r',shape=tuple(mod['input_shape']))
  w=np.memmap(td/(prefix+'.weight.f32'),dtype='<f4',mode='r',shape=tuple(mod['weight_shape']))
  saved=np.load(ROOT/calibration['sample_file']);a=saved['input_bits'];b=saved['weight_bits'];tc=saved['coordinates']
  assert np.array_equal(a,x[tc[:,0]].view(np.uint32)) and np.array_equal(b,w[tc[:,1]].view(np.uint32))
  seed=0x20261202^int.from_bytes(hashlib.sha256((profile+':'+name).encode()).digest()[:8],'little')
  flat=random.Random(seed).sample(range(96*w.shape[0]),256)
  expected=np.array([(32+i//w.shape[0],i%w.shape[0]) for i in flat]);assert np.array_equal(tc,expected)
  cr=[r for r in coords if (r['profile'],r['module'])==(profile,name)]
  assert len(cr)==256 and all((int(r['token']),int(r['channel']),int(r['seed']))==(*tc[int(r['sample'])],seed) for r in cr)
  sx=float(np.max(np.abs(x[:32])))/127.;sx=sx or 1.
  sw=np.max(np.abs(w),axis=1).astype(np.float64)/127.;sw[sw==0]=1.
  assert sx==calibration['activation_scale'] and sx.hex()==calibration['activation_scale_hex']
  assert np.array_equal(sw,np.array(calibration['weight_scales']))
  counts['coordinate_and_scale_checks']+=256
  for i in range(256):
   ref=sum(source_units(int(u))*source_units(int(v)) for u,v in zip(a[i],b[i]))
   assert ref==int(lookup[(profile,name,i,'fp32_fma')]['reference_integer_units_2^-298'])
   counts['independent_exact_golden_dots']+=1
  sa=np.ascontiguousarray(a[list(selected)]);sb=np.ascontiguousarray(b[list(selected)]);pred=np.empty(3,np.uint32)
  lib.review_dot_p32(sa.ctypes.data,sb.ctypes.data,pred.ctypes.data,3,a.shape[1])
  for j,i in enumerate(selected):
   assert int(pred[j])==int(lookup[(profile,name,i,'p32_es2_fma')]['output_bits_hex'],16)
   counts['independent_uint512_p32_dots']+=1
   for fmt,spec in [('fp32_fma',None),('bf16_fp32_fma',(8,7)),('fp16_fp32_fma',(5,10)),('e5m2_fp32_fma',(5,2))]:
    acc=0
    for u,v in zip(a[i],b[i]):
     u,v=int(u),int(v)
     if spec:u,v=narrow(u,*spec),narrow(v,*spec)
     acc=binary32_from_grid(source_units(u)*source_units(v)+(source_units(acc)<<149))
    assert acc==int(lookup[(profile,name,i,fmt)]['output_bits_hex'],16),(profile,name,i,fmt,hex(acc))
    counts['independent_integer_f32_fma_dots']+=1
  print(profile,name,'PASS',flush=True)
result={'status':'PASS','selected_indices':selected,**counts,'independent_source_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
(OUT/'accuracy-independent-review.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result,indent=2))
