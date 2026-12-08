#!/usr/bin/env python3
"""Generate timing and conditional latency results directly from archived runs."""

import csv
import json
import math
import re

from run import OUT, PRIOR, ROOT, WORKSPACE, sha

SYSTEM = ROOT / "results/review_system_20261203"
ELECTRICAL_RULES = ("max slew", "max capacitance", "max fanout")


def read_json(path):
    return json.loads(path.read_text())


def write_csv(name, rows):
    with (OUT / name).open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def assert_hashes(files):
    for relative_path, digest in files.items():
        assert sha(WORKSPACE / relative_path) == digest, relative_path


def verify_stage(tag, stage):
    manifest = read_json(OUT / f"{tag}-{stage}.json")
    assert manifest["exit_code"] == 0 and manifest["stage_completion_marker"]
    assert_hashes(manifest["inputs_sha256"])
    assert_hashes(manifest["outputs_sha256"])
    return (OUT / f"{tag}-{stage}.log").read_text()


def electrical_checks(text, label):
    start = f"DFPVU_ELECTRICAL_BEGIN stage={label}"
    end = f"DFPVU_ELECTRICAL_END stage={label}"
    assert text.count(start) == 1 and text.count(end) == 1
    electrical = text.split(start, 1)[1].split(end, 1)[0]
    result = {check: 0 for check in ELECTRICAL_RULES}
    check = None
    for row in electrical.splitlines():
        row = row.strip()
        if row in result:
            check = row
        if row.endswith("(VIOLATED)"):
            assert check is not None
            result[check] += 1
    return {"slew_violations": result["max slew"],
            "capacitance_violations": result["max capacitance"],
            "fanout_violations": result["max fanout"]}


def timing_points(tag, text, stage="EXTRACT_TIMING", label="extracted-after-sweep"):
    electrical = electrical_checks(text, label)
    matches = list(re.finditer(rf"^DFPVU_{stage} period_ns=([\d.]+)$", text, re.M))
    rows = []
    for index, match in enumerate(matches):
        period = float(match[1])
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        report = text[match.end():end]
        rows.append({
            "checkpoint": tag,
            "period_ns": period,
            "clock_mhz": 1000 / period,
            "setup_wns_ns": float(re.search(r"^worst slack max ([-\d.]+)", report, re.M)[1]),
            "hold_wns_ns": float(re.search(r"^worst slack min ([-\d.]+)", report, re.M)[1]),
            "setup_tns_ns": float(re.search(r"^tns max ([-\d.]+)", report, re.M)[1]),
            "hold_tns_ns": float(re.search(r"^tns min ([-\d.]+)", report, re.M)[1]),
            "register_only_min_period_ns": float(re.search(r"period_min = ([-\d.]+)", report)[1]),
            **electrical,
        })
    assert len(rows) == 10
    assert len(re.findall(r"DFPVU_TIMING_BOUNDARY real_clock=1 sinks=8857 reg_paths=1", text)) == 10
    return rows


def conditional_latencies():
    gemm_source = PRIOR / "gemm-results.csv"
    baseline_source = SYSTEM / "system-cycles.csv"
    rtl = read_json(PRIOR / "physical/manifest.json")["rtl_sha256"]
    system_verification = read_json(SYSTEM / "system-verification.json")
    assert rtl == system_verification["rtl_sha256"]
    verification_rows = system_verification["gemv"]
    records = []
    with gemm_source.open(newline="") as stream:
        for row in csv.DictReader(stream):
            if row["M"] != "8" or row["N"] != "8" or row["K"] != "65":
                continue
            if row["distribution"] != "near-unit" or row["seed"] != "1":
                continue
            if row["max_inflight"] != "default":
                continue
            assert int(row["exit_code"]) == int(row["exact_mismatches"]) == 0
            assert sha(PRIOR / row["log"]) == row["log_sha256"]
            cycles = int(row["cycles"])
            records.append({
                "scope": "isolated RTL ready/valid",
                "workload": "GEMM 8x8x65",
                "dfpvu_cycles": cycles,
                "ara_cycles": "",
                "dfpvu_us_if_45ns": cycles * 45 / 1000,
                "ara_us_if_45ns": "",
                "dfpvu_over_ara_clock_mhz_break_even": "",
            })
    assert len(records) == 1
    with baseline_source.open(newline="") as stream:
        source_rows = list(csv.DictReader(stream))
    assert len(source_rows) == len(verification_rows) == 3
    for row, verified in zip(source_rows, verification_rows, strict=True):
        for name in ("M", "K", "fp32_bits_checked_per_kernel", "ara_cycles", "dfpvu_cycles"):
            assert int(row[name]) == verified[name]
        dfpvu = int(row["dfpvu_cycles"])
        ara = int(row["ara_cycles"])
        assert math.isclose(ara / dfpvu, float(row["cycle_speedup"]))
        records.append({
            "scope": "historical CVA6 simulation system with non-hoisted Ara kernel",
            "workload": f"GEMV {row['M']}x{row['K']}",
            "dfpvu_cycles": dfpvu,
            "ara_cycles": ara,
            "dfpvu_us_if_45ns": dfpvu * 45 / 1000,
            "ara_us_if_45ns": ara * 45 / 1000,
            "dfpvu_over_ara_clock_mhz_break_even": dfpvu / ara,
        })
    return records, rtl, {str(source.relative_to(ROOT)): sha(source) for source in [gemm_source, baseline_source]}


def main():
    failure = read_json(OUT / "pass1-repair.json")
    assert failure["exit_code"] == 1 and not failure["stage_completion_marker"]
    assert_hashes(failure["outputs_sha256"])
    original_script = WORKSPACE / failure["command"][-1]
    expected = failure["inputs_sha256"][str(original_script.relative_to(WORKSPACE))]
    assert sha(OUT / "failed-detail-tree.tcl") == expected
    assert "RSZ-0074" in (OUT / "pass1-repair.log").read_text()

    baseline = timing_points("baseline", verify_stage("baseline", "extract"))
    assert baseline[0]["capacitance_violations"] == 602
    assert baseline[0]["slew_violations"] == 4
    assert math.isclose(baseline[0]["setup_wns_ns"], 24.823418, abs_tol=1e-5)
    assert math.isclose(baseline[0]["hold_wns_ns"], 0.072432, abs_tol=1e-5)
    rows = list(baseline)
    stages = {"baseline": {
        "route_drvs": 0,
        "antenna_violations": 0,
        "setup_hold_lowest_tested_pass_period_ns": min(
            row["period_ns"] for row in baseline
            if row["setup_wns_ns"] >= 0 and row["hold_wns_ns"] >= 0
        ),
        "all_monitored_checks_pass_at_45ns": False,
    }}
    archived_route = read_json(PRIOR / "physical/route-resume.json")
    old_log = PRIOR / "logs/physical-route-resume.txt"
    assert sha(old_log) == archived_route["log_sha256"]
    assert "DFPVU_DETAIL_ROUTE_DRVS 0" in old_log.read_text()
    assert (PRIOR / "physical/detailed-route-resume-drc.rpt").stat().st_size == 0
    for manifest_path in sorted(OUT.glob("*-extract.json")):
        tag = manifest_path.stem.removesuffix("-extract")
        if tag == "baseline" or tag.startswith("corrected"):
            continue
        stage_rows = timing_points(tag, verify_stage(tag, "extract"))
        rows.extend(stage_rows)
        route = verify_stage(tag, "route")
        assert "DFPVU_ROUTE_CONNECTED 1" in route
        drvs = int(re.search(r"^DFPVU_ROUTE_DRVS (\d+)", route, re.M)[1])
        antennas = int(re.search(r"^DFPVU_ROUTE_ANTENNAS (\d+)", route, re.M)[1])
        if tag == "targeted":
            repair = (OUT / "targeted-repair.log").read_text()
            assert "DFPVU_TARGET_EDITS resized=549 buffered=53" in repair
            input_violations = electrical_checks((OUT / "pass1-repair.log").read_text(),
                                                 "repair-input-extracted")
        else:
            repair = verify_stage(tag.removesuffix("-refreshed"), "repair")
            input_violations = electrical_checks(repair, "repair-input-extracted")
        results = stage_rows[0]
        electrically_clean = all(results[rule] == 0 for rule in input_violations)
        periods_passing_sta = [
            row["period_ns"] for row in stage_rows
            if row["setup_wns_ns"] >= 0 and row["hold_wns_ns"] >= 0
        ]
        stages[tag] = {
            "route_drvs": drvs,
            "antenna_violations": antennas,
            "electrical_repair_input": input_violations,
            "setup_hold_lowest_tested_pass_period_ns": min(periods_passing_sta, default=None),
            "all_monitored_checks_pass_at_45ns": drvs == antennas == 0 and electrically_clean
            and 45.0 in periods_passing_sta,
        }
    latencies, shared_rtl, source_sha = conditional_latencies()
    write_csv("timing-sweep.csv", rows)
    write_csv("conditional-latency.csv", latencies)
    audit = read_json(OUT / "multiplier-width-audit.json")
    assert len(audit["multiplications"]) == 8
    assert_hashes(audit["source_sha256"])
    result = {"scope": "legacy mapped standalone PvuTop single-corner signal routing and extracted STA",
              "arithmetic_matches_frozen_rtl": False,
              "multiplier_width_audit": "multiplier-width-audit.json",
              "stages": stages, "shared_frozen_rtl_sha256": shared_rtl,
              "latency_source_sha256": source_sha}
    (OUT / "verification.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
