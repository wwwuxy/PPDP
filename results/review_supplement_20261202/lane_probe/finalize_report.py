#!/usr/bin/env python3
"""Verify recorded lane experiment evidence and render its protocol/result report."""
import csv
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import run_probe as probe

here, repo = probe.HERE, probe.REPO
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--emission-mode", choices=("none", "all"), default="none")
args = parser.parse_args()
suffix = "" if args.emission_mode == "none" else "-all"
manifest_path = here / f"manifest{suffix}.json"
manifest = json.loads(manifest_path.read_text())
if "completed_utc" not in manifest:
    raise SystemExit("Experiment is not complete; do not render a final result.")
audit = {"checked_utc": datetime.now(timezone.utc).isoformat(),
         "runner_sha256": probe.sha(here / "run_probe.py"),
         "finalizer_sha256": probe.sha(Path(__file__)),
         "git_head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip(),
         "original_source_hashes_unchanged": manifest["source_unchanged"], "copies": [], "tools": {}}
initial_runner = here / "local/initial-runner.py"
if initial_runner.exists() and not suffix:
    audit["executed_initial_runner_sha256"] = probe.sha(initial_runner)
    audit["runner_version_note"] = "The initial runner was already active when the 900-second limit was specified; watch_running.py bounded that run. run_probe.py now includes this limit for reruns and fixes an unused decoder endpoint for the all-ones maxpos encoding."
watchdog_path = here / "logs/watchdog.jsonl"
if watchdog_path.exists() and not suffix:
    watchdog = [json.loads(line) for line in watchdog_path.read_text().splitlines()]
    audit["watchdog_sha256"] = probe.sha(watchdog_path)
    audit["watchdog_timeouts"] = [entry for entry in watchdog if entry["event"] == "stage_timeout"]
audit["command_log_checks"] = []
for command in manifest["commands"]:
    log_path = here / command["log"]
    marker = f"\nexit_code={command['exit_code']}\n"
    if marker not in log_path.read_text(errors="replace"):
        raise RuntimeError(f"missing final exit marker in {log_path}")
    final_hash = probe.sha(log_path)
    if final_hash != command["log_sha256"]:
        command["log_sha256_at_stage_return"] = command["log_sha256"]
        command["log_sha256"] = final_hash
        command["log_hash_note"] = "Final retained log hash recomputed after all descendant processes stopped."
    audit["command_log_checks"].append({"name": command["name"], "exit_code": command["exit_code"], "sha256": final_hash})
audit["runner_environment"] = {
    "PATH_prefix": str(probe.LOCAL / "toolchain/bin"),
    "CHISEL_FIRTOOL_PATH": str(probe.SHARED / "bin"),
    "DFPVU_PRESERVE_AGGREGATE": args.emission_mode,
    "COURSIER_CACHE": str(probe.LOCAL / "toolchain/coursier"),
    "VERILATOR_ROOT": str(repo.parent / "software/verilator_src"),
}
audit["root_source_still_matches_snapshot"] = all(
    probe.sha(repo / relative) == expected
    for relative, expected in manifest["source_sha256_before"].items())
if not audit["root_source_still_matches_snapshot"]:
    raise RuntimeError("root source changed since the experiment snapshot")
verilator = repo.parent / "software/verilator_src/bin/verilator"
env = dict(os.environ, VERILATOR_ROOT=str(verilator.parent.parent))
for label, command in [("verilator", [str(verilator), "--version"]), ("firtool", [str(probe.SHARED / "bin/firtool"), "--version"]), ("cxx", ["c++", "--version"]), ("java", ["java", "-version"]), ("python", ["python3", "--version"])]:
    output = subprocess.check_output(command, env=env, stderr=subprocess.STDOUT, text=True, timeout=30)
    audit["tools"][label] = {"argv": command, "output": output}
actual = []
table = []
for result in manifest["results"]:
    lanes = result["MAX_VECTOR_SIZE"]
    result["vector_size_encodable_prefixes"] = sorted({lanes, *range(1, min(lanes, 7) + 1)})
    result["vector_size_selector_to_prefix"] = {"0": lanes, **{str(i): i for i in range(1, min(lanes, 7) + 1)}}
    timeouts = [entry for entry in audit.get("watchdog_timeouts", []) if entry["MAX_VECTOR_SIZE"] == lanes]
    if timeouts:
        result["status_before_timeout_classification"] = result["status"]
        last = timeouts[-1]
        command = last["root_stage"]["argv"]
        kind = "ELABORATION" if "make" in command[0] else "BUILD" if any("verilator" in arg for arg in command) else "BEHAVIOR"
        result["status"] = kind + "_TIMEOUT"
        result["timeout_evidence"] = {"log": "logs/watchdog.jsonl", "reason": last["reason"], "stage": last["root_stage"]}
    copied = here / result["copy"]
    directory = copied.parent
    copy_diffs = []
    resource_count = 0
    for relative, original_hash in manifest["source_sha256_before"].items():
        destination = copied / relative
        if not destination.exists():
            raise RuntimeError(f"missing copied source: {destination}")
        if relative.startswith("src/main/resources/"):
            resource_count += 1
        if probe.sha(destination) != original_hash:
            copy_diffs.append(relative)
    elaborate_relative = "src/main/scala/pvu/Elaborate.scala"
    original = (repo / elaborate_relative).read_text()
    expected_text, substitutions = re.subn(r"MAX_VECTOR_SIZE\s*=\s*4(?=\s*,)", f"MAX_VECTOR_SIZE = {lanes}", original)
    allowed = set(copy_diffs) <= {elaborate_relative}
    exact_delta = substitutions == 1 and (copied / elaborate_relative).read_text() == expected_text
    if not allowed or not exact_delta:
        raise RuntimeError(f"unexpected copy changes for lanes={lanes}: {copy_diffs}")
    copy_audit = {"MAX_VECTOR_SIZE": lanes, "changed_source_files": copy_diffs,
                  "only_existing_constant_changed": exact_delta, "resource_files_copied": resource_count}
    audit["copies"].append(copy_audit)
    if result["status"] in ("ELABORATION_FAIL", "BUILD_FAIL", "NO_RTL") or "TIMEOUT" in result["status"]:
        table.append(f"| {lanes} | {result.get('elaboration_exit', 'skipped')} | {result.get('build_exit', 'not run')} | {result['status']} |")
        continue
    with (directory / "actual.csv").open() as stream:
        records = list(csv.DictReader(stream))
    cases = json.loads((directory / "cases.json").read_text())
    if len(records) != len(cases):
        raise RuntimeError(f"incomplete retirement records for lanes={lanes}")
    mismatches = 0
    for row, case in zip(records, cases):
        active = lanes if case["vector_size"] == 0 else case["vector_size"]
        expected = probe.encode_exact_integer(active + (case["opcode"] == 11))
        actual_bits = int(row["actual_bits"], 16)
        match = (int(row["id"]) == case["id"] == int(row["tag"]) and
                 int(row["opcode"]) == case["opcode"] == int(row["returned_opcode"]) and
                 int(row["vector_size"]) == case["vector_size"] and
                 int(row["active_prefix"]) == active and actual_bits == expected)
        if match != bool(int(row["match"])) or int(row["expected_bits"], 16) != expected:
            raise RuntimeError("recorded outcome inconsistent with independent exact recomputation")
        mismatches += not match
        actual.append({"MAX_VECTOR_SIZE": lanes, **case, "actual_bits": f"0x{actual_bits:08x}",
                       "actual_exact_value": str(probe.decode_p32(actual_bits)), "match": match,
                       "accept_edge": int(row["accept_edge"]), "retire_edge": int(row["retire_edge"])})
    table.append(f"| {lanes} | {result.get('elaboration_exit', 'reused')} | {result.get('build_exit', 'reused')} | {len(cases)-mismatches}/{len(cases)} match; {mismatches} mismatch |")
    copy_audit["records_checked"] = len(records)
    copy_audit["recomputed_mismatches"] = mismatches
probe.save(here / f"actual{suffix}.json", actual)
probe.save(here / f"audit{suffix}.json", audit)
probe.save(manifest_path, manifest)
probe.save(here / f"summary{suffix}.json", manifest["results"])
body = """# Existing MAX_VECTOR_SIZE boundary probe

This experiment measures the current source with only the existing elaboration constant changed in isolated copies. It introduces no ports, opcode meanings, format conversions, lane semantics, or source fixes. Arithmetic is Posit32/es2 with Posit inputs and outputs. IEEE input/output arithmetic and performance are outside this probe.

## Reproduce

From the DFPVU repository root:

```sh
python3 results/review_supplement_20261202/lane_probe/run_probe.py --lanes 1 2 4 8 16 --jobs 2
python3 results/review_supplement_20261202/lane_probe/finalize_report.py
```

The first command returns 1 if any elaboration, build, or behavior probe fails. This is expected when reproducing the recorded counterexamples. The second verifies the source-copy delta, complete retirements, tags/opcodes, and every expected/actual pair, retaining failed arithmetic outcomes. A verifier success means evidence consistency, not arithmetic success.

Each elaboration/build/behavior stage has a 900-second limit. A timeout remains a timeout, with no inference that elaboration or arithmetic succeeded. The initial run had already started when this budget was specified; `local/initial-runner.py` preserves that exact script and `watch_running.py` applies the budget to its verified descendant process tree. `logs/watchdog.jsonl` records observed PID/start time/command and any timeout or signal. The normal rerun entry now implements the same limit directly with an isolated subprocess group and PID/start-time validation.

Each copy contains the full `src/` tree including `src/main/resources/`, `build.sbt`, `project/build.properties`, `makefile`, `.config`, and `clean_line.py`. The only source edit is `MAX_VECTOR_SIZE = 1/2/4/8/16` in the copied `Elaborate.scala`. `make verilog` invokes sbt solely for compilation/elaboration; no Scala tests are run. The existing `DFPVU_PRESERVE_AGGREGATE=none` emission setting provides flattened ports for Verilator. This changes representation of the generated RTL, not interface or arithmetic semantics.

All writable sbt tools/caches, source copies, emitted RTL, drivers, and object directories reside under `lane_probe/local/`. `CHISEL_FIRTOOL_PATH` points to the existing shared `local/bin/` directory; its firtool wrapper invokes the existing x86 binary through QEMU. The shared reference libraries are not linked or rebuilt. `manifest.json` records command arrays, working directories, environment settings, exit codes, elapsed times, and SHA-256 hashes; `logs/` retains full stdout/stderr. `audit.json` records tool versions and verifies each copy's source delta and full resource closure. The root source/config hashes before and after the run are compared explicitly.

## Exact input and oracle

Every physical lane receives raw P32/es2 `1 = 0x40000000` in both multiplicands. Opcode 5 Dot starts at zero; opcode 11 ordered FMA starts at raw P32 `1`, making the expected exact integer `active_prefix` and `active_prefix + 1`, respectively. All expected integers 1 through 32 are derived by an independent Python `Fraction` decoder and monotonic bisection over positive finite P32 encodings. No host Float/Double conversion, SoftPosit, or DUT decoder result constructs the expected values. Exact decoding confirms `0x40000000=1`, `0x48000000=2`, `0x50000000=4`, `0x58000000=8`, and `0x60000000=16`; the complete mapping is recorded in the manifest. These exact small integer sums require no rounding assumption.

Each case is one outstanding ready/valid transaction. The source holds all operand/control bits and valid until acceptance; the sink stays ready. Requests and responses are sampled before the rising edge, with two initial reset edges excluded. Tag and returned opcode must match. Each request has a 1000-edge timeout. CSV files record acceptance/retirement edges and raw expected/actual P32 scalar results. The exact behavior is directed screening; this does not claim random arithmetic coverage, throughput, timing closure, or physical scaling.

## Existing vector_size encodability

The unchanged request and top-level `vector_size` fields are 3-bit UInt. Literal 0 selects the elaborated maximum; encodings 1 through 7 select those active prefixes when within the elaborated limit. The probe uses no out-of-range selector. MAX_VECTOR_SIZE 8 therefore exposes prefixes 1..7 and 8 via 0. MAX_VECTOR_SIZE 16 exposes prefixes 1..7 and 16 via 0; intermediate prefixes 8..15 cannot be requested through this interface. The emitted control width is recorded for every successful elaboration. Prefix 0 is not an empty vector under the existing semantics.

## Actual results

| MAX_VECTOR_SIZE | make verilog exit | Verilator build exit | Directed arithmetic results |
|---:|---:|---:|---|
""" + "\n".join(table) + "\n\n"
failed = [row for row in actual if not row["match"]]
body += "`actual.json` contains every decoded and raw expected/actual result; each `local/lanes-N/actual.csv` retains the simulator record.\n\n"
if failed:
    body += "Observed counterexamples:\n\n| Max lanes | Opcode | Selector | Active prefix | Expected | Actual |\n|---:|---:|---:|---:|---:|---:|\n"
    for row in failed:
        body += f"| {row['MAX_VECTOR_SIZE']} | {row['opcode']} | {row['vector_size']} | {row['active_prefix']} | {row['expected_integer']} ({row['expected_bits']}) | {row['actual_exact_value']} ({row['actual_bits']}) |\n"
    body += "\nAt the larger configurations with counterexamples listed above, successful elaboration and compilation do not establish full active-prefix arithmetic support. The measured failed cases must remain outside a supported full-lane claim. Source inspection locates the raw P32 Dot/FMA accumulator stages at lanes 0, 1, 2, and 3 only; this explains the measured four-term cap, while the actual results above supply the behavioral evidence. No RTL change was made to extend that path.\n"
body += "\nThe 1/2/4-lane directed cases demonstrate only these exact integer operations and available selectors. They do not establish all-format or all-operation parameter support. The 16-lane interface cannot express 8..15 active prefixes; that encodability boundary remains unchanged and no new semantics are proposed.\n"
if suffix:
    body = body.replace("--lanes 1 2 4 8 16 --jobs 2", "--lanes 16 --emission-mode all --jobs 2 --stage-timeout-seconds 900")
    body = body.replace("lane_probe/finalize_report.py\n", "lane_probe/finalize_report.py --emission-mode all\n")
    body = body.replace("DFPVU_PRESERVE_AGGREGATE=none", "DFPVU_PRESERVE_AGGREGATE=all")
    body = body.replace("provides flattened ports for Verilator", "preserves internal aggregates while keeping the observed top-level Verilator ports")
    initial_note = "The initial run had already started when this budget was specified; `local/initial-runner.py` preserves that exact script and `watch_running.py` applies the budget to its verified descendant process tree. `logs/watchdog.jsonl` records observed PID/start time/command and any timeout or signal. The normal rerun entry now implements the same limit directly with an isolated subprocess group and PID/start-time validation."
    body = body.replace(initial_note, "This separately labelled all-mode attempt uses the runner's built-in limit with an isolated subprocess group and PID/start-time validation. Its manifest and stage logs retain any timeout, normalized timeout status, and actual process exit code.")
    body = body.replace("manifest.json", "manifest-all.json").replace("audit.json", "audit-all.json").replace("actual.json", "actual-all.json")
    body = body.replace("The 1/2/4-lane directed cases demonstrate only these exact integer operations and available selectors.", "The none-mode 1/2/4-lane directed cases are recorded in protocol.md; this separate all-mode attempt measures sixteen lanes only.")
    body = body.replace("local/lanes-N/actual.csv", "local/lanes-16-all/actual.csv")
    body += "\nThis is a separately labelled follow-up using the existing aggregate-all option after aggregate-none reached its 900-second elaboration limit. The original none-mode timeout and logs remain in manifest.json and logs/lanes-16-elaborate.txt.\n"
(here / f"protocol{suffix}.md").write_text(body)
print(json.dumps({"records_verified": len(actual), "retained_arithmetic_failures": len(failed),
                  "source_unchanged": manifest["source_unchanged"], "copy_deltas_verified": len(audit["copies"])}, indent=2))
