from pathlib import Path
from collections import Counter
import csv,hashlib,json,re,datetime
ROOT=Path('/home/wuxinyu/research/DFPVU');R=ROOT/'results/review_supplement_20261202';OUT=Path('/tmp/dfpvu-independent-review-20261203');issues=[];cache={};checked=Counter()
def digest(p):
 p=Path(p);s=p.stat();key=(str(p),s.st_size,s.st_mtime_ns)
 if key not in cache:
  h=hashlib.sha256()
  with p.open('rb') as f:
   for b in iter(lambda:f.read(1<<20),b''):h.update(b)
  cache[key]=h.hexdigest()
 return cache[key]
def confirm(ok,*why):
 if not ok:issues.append(why)
def hashcheck(path,want,where):
 try:confirm(digest(path)==want,'hash',where,str(path));checked['hashes']+=1
 except FileNotFoundError:issues.append(('missing',where,str(path)))
def audit_identity(identity,where):
 d=Path(identity['root']);meta=identity['metadata']
 for f,h in identity['files'].items():hashcheck(d/f,h,where)
 dtype=json.loads((d/'reference-provenance.json').read_text())
 return meta,{v for mod in dtype['modules'] for v in mod['compute_dtypes'].values()}
profiles=('qwen3-0.6b','gemma3-1b','phi4-mini');groups={};rtls=set()
for cohort in ('auto-bf16','explicit-fp32'):
 for profile in profiles:
  key=cohort+':'+profile;groups[key]=Counter()
  suffixes=('rne-reference','long-k') if cohort=='auto-bf16' else ('fp32-input',)
  for suffix in suffixes:
   phase=profile+'-'+suffix;idx=R/(phase+'-runs.json');data=json.loads(idx.read_text());sample=R/(phase+'-snapshot.json');ss=json.loads(sample.read_text())
   for path,h in ss.items():hashcheck(R/'local'/phase/path,h,phase+' snapshot')
   inputs=json.loads((R/(phase+'-inputs.json')).read_text())
   for kind,identity in inputs['traces'].items():
    meta,dtypes=audit_identity(identity,phase+' input')
    confirm(dtypes==({'torch.bfloat16'} if cohort=='auto-bf16' else {'torch.float32'}),'cohort dtype',phase,kind,sorted(dtypes))
   for row in data:
    if row['input_class']!='real-model-trace':continue
    c=row['case'];group='direct' if c.startswith('trace_direct_') else 'long_k' if c.startswith('trace_long_') else 'matrix';groups[key][group]+=1
    confirm(row['exit_code']==0,'exit',phase,c,row['exit_code']);confirm(row['reference_library_fresh'],'library fresh',phase,c)
    for field in ('reference_manifest','trace_manifest','config'):hashcheck(R/row[field],row[field+'_sha256'],phase+' '+c+' '+field)
    log=(R/row['log']).read_text();codes=re.findall(r'command_exit_code: (\d+)',log)
    confirm(codes and all(v=='0' for v in codes),'log exit',phase,c,codes);confirm(not re.search(r'(?:mismatches\s*[=:]\s*|exact mismatches=)[1-9]',log),'log mismatch',phase,c)
    hashcheck(R/'local'/phase/'binaries'/c,row['binary_sha256'],phase+' '+c+' binary');hashcheck(R/'local'/phase/'vsrc/PvuTop.sv',row['rtl_sha256'],phase+' RTL');rtls.add(row['rtl_sha256'])
  confirm(groups[key]=={'direct':7,'matrix':15,'long_k':2},'case groups',key,dict(groups[key]))
full=[]
for row in json.loads((R/'full-linear-k-runs.json').read_text()):
 profile=row['profile'];cohort=row['cohort'];where=profile+' '+cohort;groups[cohort+':'+profile]['full_linear_k']+=1;confirm(row['exit_code']==0,'full exit',where)
 for key in ('log','input_manifest','reference_manifest'):hashcheck(R/row[key],row[key+'_sha256'],'full '+where+' '+key)
 cmd=row['command'];confirm(cmd[-3:]==['4','4','0'],'full CLI',where,cmd);hashcheck(cmd[0],row['binary_sha256'],'full binary '+where)
 identity=json.loads((R/row['input_manifest']).read_text());meta,dtypes=audit_identity(identity,'full input '+where)
 confirm(str(Path(cmd[1]).resolve())==str(Path(identity['root']).resolve()),'full trace root',where)
 widths={m['name']:m['input_shape'][1] for m in meta['modules']};confirm(widths==row['module_K'],'module K manifest',where,widths,row['module_K'])
 log=(R/row['log']).read_text();header=json.loads(log.splitlines()[0]);confirm(header['command']==cmd,'full log command',where)
 actual={m.group(1):(int(m.group(2)),int(m.group(3)),int(m.group(4))) for m in re.finditer(r'^  (\S+): trace_shape=M\d+ N\d+ K\d+ replay_tile=M(\d+) N(\d+) K(\d+)$',log,re.M)}
 confirm(actual=={m:(4,4,k) for m,k in widths.items()},'actual full tile widths',where,actual,widths)
 section=log.split('Hardware vs SoftPosit')[1].split('Posit vs ordered FP32')[0]
 counts=re.findall(r'^  (?!overall:)(\S+): elements=(\d+) exact mismatches=(\d+)$',section,re.M)
 confirm(len(counts)==len(widths) and all(n=='16' and e=='0' for _,n,e in counts),'full output modules',where,counts)
 confirm(row['outputs']==16*len(widths) and f"overall: elements={row['outputs']} exact mismatches=0" in section,'full overall',where)
 base=json.loads((R/row['base_run_index']).read_text())[-1];confirm(base['binary_sha256']==row['binary_sha256'],'full base binary',where);hashcheck(R/'local'/(profile+'-fp32-input')/'vsrc/PvuTop.sv',row['rtl_sha256'],'full RTL '+where);rtls.add(row['rtl_sha256'])
 terms=16*sum(widths.values());confirm(f'MAC terms={terms} ' in log,'full MAC terms',where,terms)
 full.append({'profile':profile,'cohort':cohort,'actual_module_K':widths,'outputs':row['outputs'],'exact_mismatches':0,'MAC_terms':terms})
summary=json.loads((R/'correctness-summary.json').read_text());confirm(summary['real_trace_passing_cases']==sum(sum(x.values()) for x in groups.values())==150,'150 aggregate',groups)
confirm(sum(x['outputs'] for x in full)==summary['full_linear_k_tested_outputs']==576,'576 aggregate');confirm(len(rtls)==1,'common RTL',sorted(rtls));hashcheck(R/'summarize_correctness.py',summary['aggregation_script_sha256'],'aggregation script')
result={'timestamp_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'scope':'Read-only hashes/logs/source audit; no model, RTL simulation, synthesis or physical tools executed','correctness':{'total_cases':150,'groups':groups,'full_K':full,'outputs':sum(x['outputs'] for x in full),'RTL_hashes':sorted(rtls)},'checked':checked,'issues':issues}
(OUT/'final-readonly-correctness-audit.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))
