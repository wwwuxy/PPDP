#!/usr/bin/env python3
"""Aggregate frozen run indices and validate their recorded evidence hashes."""
import csv
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
PROFILES = ("qwen3-0.6b", "gemma3-1b", "phi4-mini")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    rows = []
    summaries = []
    rtl_hashes = set()
    datasets = [("auto-bf16", profile, ("rne-reference", "long-k")) for profile in PROFILES]
    # The finer explicit-FP32 input cohort was added after the accuracy experiment.
    fp32_files = [ROOT / f"{profile}-fp32-input-runs.json" for profile in PROFILES]
    if any(path.exists() for path in fp32_files):
        assert all(path.exists() for path in fp32_files), "FP32 input cohort is incomplete"
        datasets += [("explicit-fp32", profile, ("fp32-input",)) for profile in PROFILES]
    for cohort, profile, suffixes in datasets:
        groups = {}
        for suffix in suffixes:
            phase = f"{profile}-{suffix}"
            for record in json.loads((ROOT / f"{phase}-runs.json").read_text()):
                if record["input_class"] != "real-model-trace":
                    continue
                assert record["exit_code"] == 0, record
                for field in ("reference_manifest", "trace_manifest", "config"):
                    assert sha(ROOT / record[field]) == record[f"{field}_sha256"], record
                assert record["reference_library_fresh"], record
                log = (ROOT / record["log"]).read_text()
                assert "command_exit_code: 0" in log
                assert not re.search(r"(?:mismatches\s*[=:]\s*|exact mismatches=)[1-9]", log)
                case = record["case"]
                group = "direct" if case.startswith("trace_direct_") else (
                    "long_k" if case.startswith("trace_long_") else "matrix")
                groups[group] = groups.get(group, 0) + 1
                rtl_hashes.add(record["rtl_sha256"])
                rows.append({"cohort": cohort, "profile": profile, "group": group, "case": case,
                             "exit_code": record["exit_code"],
                             "reference": "locally corrected SoftPosit (not pristine)",
                             "rtl_sha256": record["rtl_sha256"],
                             "reference_manifest_sha256": record["reference_manifest_sha256"],
                             "trace_manifest_sha256": record["trace_manifest_sha256"],
                             "log": record["log"]})
        assert groups == {"direct": 7, "matrix": 15, "long_k": 2}, groups
        summaries.append({"cohort": cohort, "profile": profile, "passing_cases": groups})
    full_linear_outputs = 0
    full_index = ROOT / "full-linear-k-runs.json"
    if full_index.exists():
        full_rows = json.loads(full_index.read_text())
        assert len(full_rows) == 6
        seen = set()
        for record in full_rows:
            key = (record["cohort"], record["profile"])
            assert key not in seen and record["exit_code"] == 0
            seen.add(key)
            assert sha(ROOT / record["log"]) == record["log_sha256"]
            assert sha(ROOT / record["input_manifest"]) == record["input_manifest_sha256"]
            assert sha(ROOT / record["reference_manifest"]) == record["reference_manifest_sha256"]
            binary = ROOT / "local" / f"{record['profile']}-fp32-input" / "obj_dir/VPvuTop"
            assert sha(binary) == record["binary_sha256"]
            log = (ROOT / record["log"]).read_text()
            assert f"overall: elements={record['outputs']} exact mismatches=0" in log
            rtl_hashes.add(record["rtl_sha256"])
            full_linear_outputs += record["outputs"]
            rows.append({"cohort": record["cohort"], "profile": record["profile"],
                         "group": "full_linear_k", "case": "full_linear_MAC",
                         "exit_code": 0, "reference": "locally corrected SoftPosit (not pristine)",
                         "rtl_sha256": record["rtl_sha256"],
                         "reference_manifest_sha256": record["reference_manifest_sha256"],
                         "trace_manifest_sha256": record["input_manifest_sha256"], "log": record["log"]})
            summary_row = next(row for row in summaries if (row["cohort"], row["profile"]) == key)
            summary_row["passing_cases"]["full_linear_k"] = 1
    assert len(rtl_hashes) == 1
    with (ROOT / "corrected-reference-real-trace-results.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    protocol_log = (ROOT / "logs/supported-scope-final-protocol.txt").read_text()
    assert "total samples=2296 total mismatches=0" in protocol_log
    diagnostic_log = (ROOT / "logs/float-matcher-fixed-diagnostic-protocol.txt").read_text()
    assert "total samples=2298 total mismatches=2" in diagnostic_log
    summary = {"profiles": summaries, "real_trace_passing_cases": len(rows),
               "aggregation_script_sha256": sha(Path(__file__)),
               "full_linear_k_tested_outputs": full_linear_outputs,
               "rtl_sha256": next(iter(rtl_hashes)),
               "supported_protocol_cases": 2296, "supported_protocol_mismatches": 0,
               "full_native_fp_diagnostic_cases": 2298,
               "full_native_fp_diagnostic_mismatches": 2,
               "reference_warning": "corrected FMA reference; finite validation corpus, not a proof"}
    (ROOT / "correctness-summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
