#!/usr/bin/env python3
"""Independent exact-integer/Fraction re-audit of saved ideal-reference results."""
import csv
import json
import math
from collections import defaultdict
from fractions import Fraction
from pathlib import Path

from run_reference import HERE, ROOT, KINDS, fraction_round, fraction_value, sha


def main():
    manifest=json.loads((HERE/"manifest.json").read_text())
    count=0
    for field in ("immutable_inputs_sha256","implementation_sha256"):
        for filename,expected in manifest[field].items():
            assert sha(ROOT/filename)==expected,filename
            count+=1
    for row in manifest["samples"]:
        assert sha(ROOT/row["encoded_sample"])==row["encoded_sample_sha256"]
        assert sha(ROOT/row["source_sample"])==row["source_sample_sha256"]
        count+=2
    assert (HERE/"coordinates.csv").read_bytes()==(HERE.parent/"accuracy/coordinates.csv").read_bytes()
    rows=list(csv.DictReader((HERE/"dots.csv").open()))
    checked=[]; groups=defaultdict(list)
    for r in rows:
        t=Fraction(int(r["T_integer_units_2^-298"]),1<<298)
        q=Fraction(int(r["Q_integer_units_2^-240"]),1<<240)
        ordered=fraction_value(int(r["ordered_p32_hex"],16))
        ideal=fraction_value(int(r["ideal_p32_hex"],16))
        assert fraction_round(q)==int(r["ideal_p32_hex"],16)
        expected=(q-t,ordered-q,ideal-q,ordered-t,ideal-t,ideal-ordered)
        for name,value in zip(KINDS,expected): assert float(value)==float(r[name]),(name,r)
        assert float(t)==float(r["T"])
        assert int(r["ordered_equals_ideal"])==int(ordered==ideal)
        assert abs(int(r["Q_integer_units_2^-240"])) <= int(r["prefix_abs_max_integer_units_2^-240"])
        assert int(r["prefix_magnitude_bits"])==int(r["prefix_abs_max_integer_units_2^-240"]).bit_length()
        groups[(r["profile"],r["module"])].append(r)
        checked.append((abs(ideal-t),abs(ordered-t)))
    summaries=json.loads((HERE/"per-projection.json").read_text())
    for r in summaries:
        rs=groups[(r["profile"],r["module"])]; name=r["error"]
        sse=math.fsum(float(x[name])**2 for x in rs)
        refsq=math.fsum(float(x["T"])**2 for x in rs)
        assert len(rs)==r["n"]==256
        assert sse==r["sse"] and refsq==r["T_sumsq"]
        assert math.sqrt(sse/refsq)==r["nrmse_vs_T"]
        assert max(abs(float(x[name])) for x in rs)==r["max_abs_error"]
    pooled=json.loads((HERE/"pooled.json").read_text())
    for r in pooled:
        selected=[x for x in summaries if x["error"]==r["error"] and
                  (r["profile"]=="ALL" or x["profile"]==r["profile"])]
        assert sum(x["n"] for x in selected)==r["n"]
        assert math.sqrt(math.fsum(x["sse"] for x in selected)/math.fsum(x["T_sumsq"] for x in selected))==r["nrmse_vs_T"]
    report={"status":"PASS","saved_dot_rows_checked":len(rows),
            "all_final_roundings_checked_with_independent_Fraction_virtual_U1":len(rows),
            "exact_error_decomposition_rows_checked":len(rows),"hashes_checked":count,
            "projection_aggregate_rows_checked":len(summaries),"pooled_aggregate_rows_checked":len(pooled),
            "ideal_total_error_smaller_n":sum(a<b for a,b in checked),
            "ideal_total_error_larger_n":sum(a>b for a,b in checked),
            "ideal_total_error_equal_n":sum(a==b for a,b in checked),
            "verifier_sha256":sha(Path(__file__))}
    (HERE/"independent-verification.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report,indent=2))


if __name__=="__main__": main()
