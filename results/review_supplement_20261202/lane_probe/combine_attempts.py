#!/usr/bin/env python3
"""Combine separately preserved emission-mode attempts without replacing either."""
import json
import run_probe as probe

here = probe.HERE
rows, actual, attempts = [], [], []
source_snapshots = []
for mode, suffix in (("none", ""), ("all", "-all")):
    manifest = json.loads((here / f"manifest{suffix}.json").read_text())
    if "completed_utc" not in manifest:
        raise RuntimeError(f"{mode} attempt is incomplete")
    checked = json.loads((here / f"actual{suffix}.json").read_text())
    audit = json.loads((here / f"audit{suffix}.json").read_text())
    if not audit["root_source_still_matches_snapshot"]:
        raise RuntimeError(f"{mode} source audit failed")
    source_snapshots.append(manifest["source_sha256_before"])
    attempts.append({"preserve_aggregate": mode, "manifest": f"manifest{suffix}.json",
                     "manifest_sha256": probe.sha(here / f"manifest{suffix}.json"),
                     "source_unchanged": manifest["source_unchanged"],
                     "actual_records": len(checked), "mismatches": sum(not row["match"] for row in checked)})
    rows.extend({"preserve_aggregate": mode, **row} for row in manifest["results"])
    actual.extend({"preserve_aggregate": mode, **row} for row in checked)
same_snapshot = source_snapshots[0] == source_snapshots[1]
probe.save(here / "combined_summary.json", {"attempts": attempts, "same_root_source_snapshot": same_snapshot,
                                          "results": rows, "total_records": len(actual),
                                          "total_mismatches": sum(not row["match"] for row in actual)})
probe.save(here / "combined_actual.json", actual)
all_result = next(row for row in rows if row["preserve_aggregate"] == "all")
all_actual = [row for row in actual if row["preserve_aggregate"] == "all"]
paragraph = "\n<!-- all-follow-up -->\n## Separate aggregate-all attempt\n\n"
paragraph += "After the sixteen-lane aggregate-none elaboration reached its 900-second limit, the same source snapshot was attempted with the existing aggregate-all emission option. Original none-mode logs and results remain preserved.\n\n"
paragraph += f"All-mode outcome: **{all_result['status']}**; elaboration exit `{all_result.get('elaboration_exit', 'reused')}`, Verilator build exit `{all_result.get('build_exit', 'not run')}`. "
if all_actual:
    paragraph += f"Of {len(all_actual)} exact integer directed cases, {sum(row['match'] for row in all_actual)} match and {sum(not row['match'] for row in all_actual)} mismatch. "
else:
    paragraph += "No all-mode behavioral result was obtained. "
paragraph += "See [protocol-all.md](protocol-all.md), `manifest-all.json`, and `combined_summary.json` for the separately labelled evidence. A timeout does not establish success or impossibility of this parameter.\n\n"
paragraph += "Reproduce the additional bounded attempt and combine the reports:\n\n```sh\npython3 results/review_supplement_20261202/lane_probe/run_probe.py --lanes 16 --emission-mode all --jobs 2 --stage-timeout-seconds 900\npython3 results/review_supplement_20261202/lane_probe/finalize_report.py --emission-mode all\npython3 results/review_supplement_20261202/lane_probe/combine_attempts.py\n```\n"
protocol = here / "protocol.md"
protocol.write_text(protocol.read_text().split("\n<!-- all-follow-up -->")[0] + paragraph)
print(json.dumps({"same_root_source_snapshot": same_snapshot, "actual_records": len(actual),
                  "arithmetic_mismatches": sum(not row["match"] for row in actual),
                  "all_mode_status": all_result["status"]}, indent=2))
