from pathlib import Path
from collections import Counter
from fractions import Fraction
import csv,datetime,hashlib,json,re
ROOT=Path('/home/wuxinyu/research/DFPVU');R=ROOT/'results/review_supplement_20261202';OUT=Path('/tmp/dfpvu-independent-review-20261203');issues=[];cache={};count=0
def sha(p):
 p=Path(p);s=p.stat();k=(str(p),s.st_size,s.st_mtime_ns)
 if k not in cache:
  h=hashlib.sha256()
  with p.open('rb') as f:
   for b in iter(lambda:f.read(1<<20),b''):h.update(b)
  cache[k]=h.hexdigest()
 return cache[k]
def confirm(v,*why):
 if not v:issues.append(why)
def chk(p,w,why):
 global count
 try:confirm(sha(p)==w,'hash',why,str(p));count+=1
 except FileNotFoundError:issues.append(('missing',why,str(p)))
def posit(raw):
 if raw==0:return Fraction(0)
 neg=raw>>31;u=(-raw)&0xffffffff if neg else raw;t=f'{u:032b}'[1:];run=len(t)-len(t.lstrip(t[0]));k=run-1 if t[0]=='1' else -run;rest=t[run+1:];e=int((rest[:2]+'00')[:2],2);f=rest[2:];sig=(1<<len(f))+(int(f,2) if f else 0);exp=4*k+e-len(f);v=Fraction(sig)*(Fraction(2)**exp);return -v if neg else v
p=R/'lane_probe';combined=json.loads((p/'combined_summary.json').read_text());actual=json.loads((p/'combined_actual.json').read_text());lane_summary=[]
for attempt in combined['attempts']:
 chk(p/attempt['manifest'],attempt['manifest_sha256'],'lane manifest');m=json.loads((p/attempt['manifest']).read_text());confirm(m['source_sha256_before']==m['source_sha256_after'] and m['source_unchanged'],'lane source unchanged',attempt['preserve_aggregate'])
 for command in m['commands']:chk(p/command['log'],command['log_sha256'],'lane command log')
for row in combined['results']:
 lane=row['MAX_VECTOR_SIZE'];mode=row['preserve_aggregate'];d=p/row['copy'];chk(d/'src/main/scala/pvu/Elaborate.scala',row['elaborate_scala_sha256'],'lane elaborator')
 if row['status']=='ELABORATION_TIMEOUT':
  confirm(lane==16 and row['elaboration_exit'] in (124,-15),'lane timeout',row)
  command=next(x for x in json.loads((p/('manifest-all.json' if mode=='all' else 'manifest.json')).read_text())['commands'] if x['name']==('lanes-16-all-elaborate' if mode=='all' else 'lanes-16-elaborate'))
  confirm(command['seconds']>=899,'lane timeout duration',mode,command['seconds']);lane_summary.append({'lanes':lane,'mode':mode,'status':row['status'],'exit':row['elaboration_exit'],'seconds':command['seconds']});continue
 chk(d/'vsrc/PvuTop.sv',row['rtl_sha256'],'lane RTL');chk(d.parent/'probe.cpp',row['driver_sha256'],'lane driver');chk(d.parent/'obj_dir/VPvuTop',row['executable_sha256'],'lane binary');chk(d.parent/'actual.csv',row['actual_csv_sha256'],'lane actual CSV')
 raw=list(csv.DictReader((d.parent/'actual.csv').open()));sel=[x for x in actual if x['MAX_VECTOR_SIZE']==lane and x['preserve_aggregate']==mode];confirm(len(raw)==len(sel),'lane row count',lane)
 for a,b in zip(raw,sel):
  for k in ('id','opcode','vector_size','active_prefix','accept_edge','retire_edge'):confirm(int(a[k])==b[k],'lane raw identity',lane,k)
  confirm(a['expected_bits']==b['expected_bits'] and a['actual_bits']==b['actual_bits'],'lane raw bits',lane)
  confirm(posit(int(a['expected_bits'],16))==b['expected_integer'],'lane exact expected',lane,a['id']);confirm(posit(int(a['actual_bits'],16))==Fraction(b['actual_exact_value']),'lane exact actual',lane,a['id'])
  confirm(bool(int(a['match']))==b['match']==(a['expected_bits']==a['actual_bits']),'lane match',lane,a['id']);confirm(int(a['tag'])==int(a['id']) and int(a['returned_opcode'])==int(a['opcode']),'lane tag/op',lane,a['id'])
 lane_summary.append({'lanes':lane,'mode':mode,'rows':len(raw),'mismatches':sum(not x['match'] for x in sel),'status':row['status']})
confirm(sum(not x['match'] for x in actual)==combined['total_mismatches']==8,'lane mismatch total');confirm(sum(x['MAX_VECTOR_SIZE']<8 for x in actual)==20,'small lane count')
P=R/'physical';guard=json.loads((P/'timing-guard-tests-v2.json').read_text());guard_summary=[]
for f,h in guard['scripts'].items():chk(P/f,h,'guard script')
for case in guard['cases']:
 chk(R/case['log'],case['log_sha256'],'guard log');confirm(case['exit_code']==case['expected_exit'],'guard exit',case['case']);text=(R/case['log']).read_text();confirm(('DFPVU_TIMING_BOUNDARY real_clock=1' in text) if case['case']=='valid' else True,'valid guard output');confirm('LEGACY_BAD_BOUNDARY_RETURNED_SUCCESS' in text if case['case']=='legacy_virtual' else True,'legacy reproduction');guard_summary.append({k:case[k] for k in ('case','exit_code')})
physical=[]
for folder in (R,ROOT/'results/review_supplement_20261203_tied_ppa'):
 ph=folder/'physical';manifest=ph/'manifest.json';m=json.loads(manifest.read_text());chk(folder/'local/physical/PvuTop-mapped.v',m['netlist_sha256'],'physical mapped');chk(ROOT/'vsrc/PvuTop.sv',m['rtl_sha256'],'physical RTL');chk(ROOT.parent/'software/bin/openroad',m['openroad_sha256'],'physical OpenROAD');chk(ROOT/'openroad/nangate45/constraint.sdc',m['sdc_sha256'],'physical SDC')
 for f,h in m['scripts'].items():chk(ph/f,h,'physical script')
 for f,h in m['library'].items():chk(ROOT.parent/'software/openroad_src/test/Nangate45'/f,h,'physical library')
 records=json.loads((ph/'runs.json').read_text())
 if folder==R:
  for index,mf in [('screening-runs.json','screening-manifest.json'),('route-retry-run.json','route-retry-manifest.json')]:
   rr=json.loads((ph/index).read_text());rr=rr if isinstance(rr,list) else [rr]
   sm=json.loads((ph/mf).read_text())
   for f,h in sm['scripts'].items():chk(ph/f,h,'screen/retry script')
   for row in rr:row['_audit_manifest']=mf;row['_audit_prefix']='screened-' if index=='screening-runs.json' else '';records.append(row)
 for row in records:
  mf=ph/row.get('_audit_manifest','manifest.json');chk(mf,row['manifest_sha256'],'physical row manifest');chk(folder/row['log'],row['log_sha256'],'physical log');stage=row.get('stage',row.get('job','route'));job=row.get('job',stage);text=(folder/row['log']).read_text()
  if 'checkpoint_sha256' in row:
   checkpoint=folder/'local/physical'/(row.get('_audit_prefix','')+stage+'.odb');chk(checkpoint,row['checkpoint_sha256'],'physical checkpoint')
  if row['exit_code']==0 and stage in ('mapped','place','cts','grt'):confirm('DFPVU_TIMING_BOUNDARY real_clock=1' in text,'physical sanity absent',str(folder),job)
  e={'directory':folder.name,'job':job,'stage':stage,'exit_code':row['exit_code']}
  if job.startswith('sweep-'):
   block=re.search(r'DFPVU_SWEEP stage=\w+ period_ns=45\n(.*?)(?=DFPVU_SWEEP|\Z)',text,re.S);text45=block.group(1) if block else '';confirm(bool(block),'45ns sweep block',str(folder),job)
  else:text45=text
  for key,pat in [('hold_ns',r'worst slack min ([+-]?[\d.]+)'),('setup_wns_ns',r'worst slack max ([+-]?[\d.]+)'),('register_min_period_ns',r'period_min = ([\d.]+)')]:
   found=re.search(pat,text45)
   if found:e[key]=float(found.group(1))
  physical.append(e)
  if row['exit_code']==124:confirm('COMMAND_TIMEOUT' in text,'physical timeout marker',job)
stat=json.loads((P/'synth-checkpoint-stat.json').read_text())['modules']['\\PvuTop'];confirm(stat['num_cells']==453231 and abs(stat['area']-508852.148003)<1e-6,'mapped totals')
result={'timestamp_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'scope':'Read-only artifact/source audit; no execution of hardware, model, synthesis or physical tools','hashes_checked':count,'lane_results':lane_summary,'timing_guards':guard_summary,'physical_completed_records_at_audit':physical,'mapping':{'cells':stat['num_cells'],'area_um2':stat['area']},'claim_limit':'Initial 45ns GRT remains negative; tied-flow only completed indexed stages are audited. No closure/frequency/energy claim.','issues':issues}
(OUT/'final-readonly-lane-physical-audit.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))
