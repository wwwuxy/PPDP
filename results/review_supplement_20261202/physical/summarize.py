#!/usr/bin/env python3
"""Summarize stage-qualified physical observations, preserving every failure."""
import csv
import hashlib
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUT = HERE.parent
TIED = ROOT / "results/review_supplement_20261203_tied_ppa"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def number(text, pattern):
    match = re.search(pattern, text)
    return float(match.group(1)) if match else None


def summarize_job(base, attempt, record, manifest_name):
    log = base / record["log"]
    assert sha(log) == record["log_sha256"], log
    assert sha(base / "physical" / manifest_name) == record["manifest_sha256"]
    text = log.read_text()
    pieces = re.split(r"DFPVU_SWEEP stage=(\w+) period_ns=([\d.]+)\n", text)
    sections = [(pieces[i], float(pieces[i + 1]), pieces[i + 2])
                for i in range(1, len(pieces), 3)] if len(pieces) > 1 else [
                    (record.get("stage", record.get("job")), 45.0, text)]
    rows = []
    for stage, period, section in sections:
        boundary = re.search(r"DFPVU_TIMING_BOUNDARY real_clock=1 sinks=(\d+) reg_paths=(\d+)", section)
        setup = number(section, r"worst slack max ([-\d.]+)")
        hold = number(section, r"worst slack min ([-\d.]+)")
        minimum = number(section, r"period_min = ([\d.]+)")
        if setup is not None:
            assert boundary and int(boundary.group(1)) > 0 and int(boundary.group(2)) > 0
        drvs = number(section, r"DFPVU_DETAIL_ROUTE_DRVS (\d+)")
        electrical = None
        if (setup is not None and record["exit_code"] == 0
                and not record.get("job", "").startswith("sweep-")):
            electrical = 0
            for block in re.finditer(r"\nmax (?:capacitance|slew|fanout)\n(.*?)(?=\nmax (?:capacitance|slew|fanout)\n|\Z)", section, re.S):
                electrical += block.group(1).count("(VIOLATED)")
        status = "stage_completed"
        if record["exit_code"] != 0:
            status = "timeout" if record["exit_code"] == 124 else "execution_failed"
        elif drvs is not None and drvs > 0:
            status = "routed_with_DRC_violations"
        elif drvs == 0:
            status = "signal_routed_zero_reported_DRVs"
        elif setup is not None and (setup < 0 or (hold is not None and hold < 0) or electrical):
            status = "timing_or_electrical_violations"
        rows.append({"attempt": attempt, "stage": stage, "period_ns": period,
                     "exit_code": record["exit_code"], "status": status,
                     "setup_wns_ns": setup, "hold_worst_margin_ns": hold,
                     "diagnostic_reg_min_period_ns": minimum,
                     "area_um2_reported": number(section, r"Design area ([\d.]+) um"),
                     "reported_electrical_violations": electrical,
                     "detailed_route_DRVs": drvs,
                     "clock_sinks": int(boundary.group(1)) if boundary else None,
                     "log": str(log.relative_to(ROOT)), "log_sha256": sha(log)})
    return rows


def main():
    rows = []
    groups = [(OUT, "initial", "runs.json", "manifest.json"),
              (OUT, "screening_no_setup_repair", "screening-runs.json", "screening-manifest.json"),
              (TIED, "tied_no_setup_repair", "runs.json", "manifest.json")]
    for base, attempt, index_name, manifest_name in groups:
        index = base / "physical" / index_name
        if not index.exists():
            continue
        for record in json.loads(index.read_text()):
            rows.extend(summarize_job(base, attempt, record, manifest_name))
    route_retry = HERE / "route-retry-run.json"
    if route_retry.exists():
        record = json.loads(route_retry.read_text())
        record["stage"] = "route-v2"
        rows.extend(summarize_job(OUT, "screening_route_retry", record, "route-retry-manifest.json"))
    empty_pg_retry = TIED / "physical/route-empty-pg-run.json"
    if empty_pg_retry.exists():
        record = json.loads(empty_pg_retry.read_text())
        record["stage"] = "route-empty-pg"
        rows.extend(summarize_job(TIED, "tied_empty_PG_placeholder", record,
                                  "route-empty-pg-manifest.json"))
    with (HERE / "stage-summary.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    summary = {"observations": rows,
               "qualification": "stage diagnostics, no signoff/energy/frequency-superiority claim",
               "synthesis_failures": json.loads((HERE / "synthesis-runs.json").read_text()),
               "summary_script_sha256": sha(Path(__file__))}
    (HERE / "stage-summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps({"observations": len(rows), "tied_completed_stages": sorted({
        row["stage"] for row in rows if row["attempt"] == "tied_no_setup_repair"
        and row["exit_code"] == 0})}, indent=2))


if __name__ == "__main__":
    main()
