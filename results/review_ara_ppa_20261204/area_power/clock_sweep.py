#!/usr/bin/env python3
"""Estimate paired Add/Mul energy at a second common clock using the routed SAIF."""
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
import os
import re
import subprocess

from activity import HERE, ROOT, sha256


PERIOD_NS = 20
WORK = HERE / "local" / "clock20"
TCL = WORK / "estimate.tcl"


def change_time(match):
    amount = int(match[2]) * PERIOD_NS
    assert amount % 45 == 0
    return f"({match[1]} {amount // 45})"


def sweep(row):
    endpoint, workload = row["endpoint"], row["workload"]
    name = f"{endpoint}-{workload}"
    previous = HERE / "local/corrected" / endpoint / "addmul" / f"routed-{workload}.saif.gz"
    provenance = HERE / f"corrected-{endpoint}-addmul-routed-{workload}-simulation.json"
    assert sha256(previous) == json.loads(provenance.read_text())["saif_sha256"]
    saif = WORK / f"{name}.saif.gz"
    with gzip.open(previous, "rt") as stream, gzip.open(saif, "wt") as output:
        for line in stream:
            output.write(re.sub(r"\((DURATION|T0|T1|TX) (\d+)\)", change_time, line))
    log = HERE / f"clock20-{name}.log"
    env = dict(os.environ, DFPVU_POWER_ENDPOINT=endpoint,
               DFPVU_POWER_STAGE="routed", DFPVU_POWER_VARIANT="addmul",
               DFPVU_POWER_WORKLOAD=workload, DFPVU_SWEEP_PERIOD_NS=str(PERIOD_NS),
               DFPVU_SWEEP_SAIF=str(saif))
    argv = [str(ROOT / "software/bin/openroad"), "-no_init", "-no_splash", "-exit", str(TCL)]
    with log.open("x") as output:
        subprocess.run(argv, cwd=HERE, env=env, stdout=output, stderr=subprocess.STDOUT,
                       timeout=150, check=True)
    text = log.read_text()
    power = json.loads(text[text.rindex("\n{"):])["Total"]
    annotated = int(re.search(r"^saif\s+(\d+)\s*$", text, re.M)[1])
    assert annotated == row["annotated_pins"]
    setup = float(re.search(r"^worst slack max (-?[\d.]+)", text, re.M)[1])
    hold = float(re.search(r"^worst slack min (-?[\d.]+)", text, re.M)[1])
    return {"endpoint": endpoint, "workload": workload, "clock_ns": PERIOD_NS,
            "verified_zero_delay_results": row["results"], "cycles": row["cycles"],
            "duration_us": row["cycles"] * PERIOD_NS / 1000, "total_power_mw": power["total"] * 1_000,
            "total_pj_per_result": power["total"] * row["cycles"] * PERIOD_NS * 1000 / row["results"],
            "setup_wns_ns": setup, "hold_wns_ns": hold, "electrical_violations": text.count("(VIOLATED)"),
            "log": log.name, "sha256": {str(p.relative_to(HERE)): sha256(p)
                                        for p in (previous, saif, log)}}


def main():
    summary = HERE / "summary.json"
    rows = [row for row in json.loads(summary.read_text())["power_estimates"] if row["stage"] == "routed"]
    assert len(rows) == 6 and all(row["clock_ns"] == 45 for row in rows)
    source = HERE / "physical.tcl"
    text = source.read_text().replace(
        "set out [file normalize [file dirname [info script]]]",
        "set out [file normalize [file join [file dirname [info script]] ../..]]")
    text = text.replace("set period 45.0", "set period $::env(DFPVU_SWEEP_PERIOD_NS)")
    text = text.replace("[file join $work $stage-$workload.saif.gz]", "$::env(DFPVU_SWEEP_SAIF)")
    WORK.mkdir(parents=True, exist_ok=True)
    TCL.write_text(text)
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(sweep, rows))
    output = {"base_summary_sha256": sha256(summary), "tcl_sha256": sha256(TCL),
              "method": "post-route RC; fixed cycle-level switching trace rescaled to common period",
              "rows": results}
    (HERE / "clock20.json").write_text(json.dumps(output, indent=2) + "\n")
    for row in results:
        print(row["endpoint"], row["workload"], f'{row["setup_wns_ns"]:+.3f} ns setup',
              f'{row["total_power_mw"]:.4f} mW', f'{row["total_pj_per_result"]:.4f} pJ/result')


if __name__ == "__main__":
    main()
