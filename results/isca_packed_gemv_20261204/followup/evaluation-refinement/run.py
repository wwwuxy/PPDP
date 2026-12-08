#!/usr/bin/env python3
"""Add grant intervals around the batch-dependent GEMV bandwidth transition."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
FOLLOWUP = HERE.parent
sys.path.insert(0, str(FOLLOWUP))
from bench_batch import measure, sha  # noqa: E402


def run_case(case):
    model, m, k = case["model"], case["m"], case["k"]
    batch, arm = case["batch"], case["arm"]
    stem = f"{model}-k{k}-b{batch}-{arm}"
    fixture = FOLLOWUP / f"local/batch-fixtures/{stem}.bin"
    assert sha(fixture) == case["fixture_sha256"], fixture
    rows = []
    for interval in (3, 5, 6, 7):
        log = HERE / "logs" / f"{stem}-i{interval}.log"
        result = measure(fixture, m, k, batch, arm, case["weight_bytes"],
                         interval, 12, log)
        assert result["interval"] == interval and result["memory_latency"] == 12
        rows.append(dict(model=model, nrmse=case["nrmse"], **result))
    return rows


def main():
    historical = json.loads((FOLLOWUP / "batch-sweep.json").read_text())
    baseline = [r for r in historical if r["k"] in (3072, 6912)
                and r["arm"] in ("p16", "fp32") and r["interval"] == 4]
    assert len(baseline) == 12
    (HERE / "logs").mkdir(exist_ok=True)
    with ThreadPoolExecutor(max_workers=6) as pool:
        rows = [row for group in pool.map(run_case, baseline) for row in group]
    assert len(rows) == 48
    assert len({(r["model"], r["batch"], r["arm"], r["interval"]) for r in rows}) == len(rows)
    target = HERE / "batch-grants.json"
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(rows, indent=2) + "\n")
    temporary.replace(target)
    print(f"{len(rows)} bit-exact cases, {sum(r['m']*r['batch'] for r in rows)} output words")


if __name__ == "__main__":
    main()
