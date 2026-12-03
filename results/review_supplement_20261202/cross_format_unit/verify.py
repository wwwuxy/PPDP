#!/usr/bin/env python3
"""Audit all native event tuples, per-lane dispatch/completion, hashes and errors."""
import csv
from collections import Counter
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import struct


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    p=Path(__file__).resolve().parent;r=p.parents[2]
    datasets={d['name']:d for d in json.loads((p/'inputs/datasets.json').read_text())}
    summaries=json.loads((p/'summary.json').read_text())
    manifest=json.loads((p/'manifest.json').read_text())
    for name,expected in manifest['input_sha256'].items():assert sha(r/name)==expected,name
    for boundary in ('dfpvu','fpnew'):
        for name,expected in manifest['build_'+boundary]['source_sha256'].items():assert sha(r/name)==expected,name
        for name,expected in manifest['build_'+boundary].get('include_sha256',{}).items():assert sha(r/name)==expected,name
    first={};active_checked=0;inactive_checked=0;flags=Counter();lanes_checked=0
    records={name:{v[0]:v for v in struct.iter_unpack('<28I',(p/'inputs'/(name+'.bin')).read_bytes())} for name in datasets}
    for s in summaries:
        name=s['name'];dataset=name.rsplit('-',2)[0];table=records[dataset]
        with (p/'events'/(name+'-events.csv')).open() as stream:events=list(csv.DictReader(stream))
        assert len(events)==4*len(table)
        assert s['exit_code']==s['mismatches']==s['protocol_errors']==0
        assert s['accepted']==s['retired']==len(table)
        assert s['scalar_results']==sum(v[3] for v in table.values())
        unique=set();edges={};actual={}
        for e in events:
            row,lane=int(e['row_id']),int(e['lane']);v=table[row]
            assert (row,lane) not in unique;unique.add((row,lane))
            aoff,goff=(4,20) if s['boundary']=='fpnew' else (12,24)
            assert int(e['a'],16)==v[aoff+lane] and int(e['b'],16)==v[aoff+4+lane]
            assert int(e['expected'],16)==v[goff+lane]==int(e['actual'],16)
            assert e['match']=='1' and int(e['opcode'])==v[1]
            ae,re=int(e['accept_edge']),int(e['retire_edge'])
            assert ae<re
            edges[row]=(ae,re)
            actual[(row,lane)]=(e['actual'],e['flags'])
            if lane<v[3]:active_checked+=1
            else:inactive_checked+=1;assert int(e['actual'],16)==0 and int(e['flags'])==0
            if s['boundary']=='fpnew' and lane<v[3]:
                flags[int(e['flags'])]+=1
                if s['scope']=='exact':assert int(e['flags'])==0
        key=(dataset,s['boundary'])
        if key not in first:first[key]=actual
        else:assert first[key]==actual
        assert min(a for a,b in edges.values())==s['first_accept_edge']
        assert max(b for a,b in edges.values())==s['last_retire_edge']
        assert s['diagnostic_cycles']==s['last_retire_edge']-s['first_accept_edge']+1
        if s['boundary']=='fpnew':
            with (p/'events'/(name+'-lanes.csv')).open() as stream:lane_events=list(csv.DictReader(stream))
            internal={}
            for e in lane_events:
                key=(int(e['tag']),int(e['lane']),e['event'])
                assert key not in internal;internal[key]=int(e['edge'])
            assert len(internal)==2*s['scalar_results']
            for row,v in table.items():
                for lane in range(v[3]):
                    accepted=internal[(row,lane,'accept')];complete=internal[(row,lane,'complete')]
                    assert edges[row][0]<accepted<complete<edges[row][1]
                    lanes_checked+=1
    exact_errors=0;trace_errors=0
    with (p/'inputs/errors.csv').open() as stream:
        for e in csv.DictReader(stream):
            A,B,T,Q,R=map(Fraction,(e['a_encoded_value'],e['b_encoded_value'],e['truth_T'],e['encoded_exact_Q'],e['rounded_R']))
            op=datasets[e['dataset']]['op']
            assert Q==(A+B if op==1 else A*B)
            assert Fraction(e['input_effect_Q_minus_T'])==Q-T
            assert Fraction(e['rounding_R_minus_Q'])==R-Q
            assert Fraction(e['total_R_minus_T'])==R-T
            assert (Q-T)+(R-Q)==R-T
            if datasets[e['dataset']]['scope']=='exact':
                assert A==Fraction(e['a_original']) and B==Fraction(e['b_original']) and R==T
                exact_errors+=1
            else:trace_errors+=1
    record={'native_runs':len(summaries),'active_result_events':active_checked,
            'inactive_zero_result_events':inactive_checked,'fpnew_lane_transactions_checked':lanes_checked,
            'exact_error_rows_verified':exact_errors,'trace_error_rows_verified':trace_errors,
            'fpnew_raw_status_histogram':dict(flags),'hashes_passed':True,
            'calendar_result_identity_passed':True,'event_tuple_and_edge_checks_passed':True,
            'per_lane_exactly_once_and_tag_order_passed':True,'error_decomposition_passed':True}
    (p/'verification.json').write_text(json.dumps(record,indent=2)+'\n')
    print(json.dumps(record,indent=2))


if __name__=='__main__':
    main()
