#!/usr/bin/env python3
"""Summarize corrected-map timing and preserve each stage's RC scope."""

import json
import re

from run import OUT
from summarize import timing_points, verify_stage, write_csv


def status(rows):
    passed = [row["period_ns"] for row in rows
              if row["setup_wns_ns"] >= 0 and row["hold_wns_ns"] >= 0]
    return {
        "lowest_setup_hold_pass_period_ns": min(passed, default=None),
        "passes_setup_hold_at_45ns": 45.0 in passed,
        "electrical_checks_at_45ns": {
            key: value for key, value in rows[0].items() if key.endswith("_violations")
        },
    }


def routing(tag):
    route = verify_stage(tag, "route")
    return {
        "geom_drvs": int(re.search(r"^DFPVU_ROUTE_DRVS (\d+)", route, re.M)[1]),
        "connected": bool(int(re.search(r"^DFPVU_ROUTE_CONNECTED ([01])", route, re.M)[1])),
        "antenna_violations": int(re.search(r"^DFPVU_ROUTE_ANTENNAS (\d+)", route, re.M)[1]),
    }


def main():
    grt = verify_stage("corrected", "grt-sweep")
    rows = timing_points("corrected GRT estimates", grt, "GRT_TIMING", "grt-estimated")
    info = {"grt_estimated": status(rows)}
    route_manifest = OUT / "corrected-route.json"
    if route_manifest.exists():
        route_metadata = json.loads(route_manifest.read_text())
        info["route_attempt_exit"] = route_metadata["exit_code"]
        if route_metadata["stage_completion_marker"] and route_metadata["exit_code"] == 0:
            info["detailed_route"] = routing("corrected")
    if (OUT / "corrected-extract.json").exists():
        postroute = verify_stage("corrected", "extract")
        extracted = timing_points("corrected extracted", postroute)
        info["extracted"] = status(extracted)
        rows.extend(extracted)
    if (OUT / "corrected-resume-route.json").exists():
        info["resumed_route"] = routing("corrected-resume")
    if (OUT / "corrected-resume-extract.json").exists():
        after_resume = timing_points("corrected resumed extracted", verify_stage("corrected-resume", "extract"))
        info["resumed_extracted"] = status(after_resume)
        rows.extend(after_resume)
    write_csv("corrected-timing-sweep.csv", rows)
    (OUT / "corrected-verification.json").write_text(json.dumps(info, indent=2) + "\n")
    print(json.dumps(info, indent=2))


if __name__ == "__main__":
    main()
