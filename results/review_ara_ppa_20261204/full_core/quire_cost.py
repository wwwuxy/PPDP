#!/usr/bin/env python3
"""Rerun the existing accumulator area experiment with corrected multiplication."""
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json

from implement import DFPVU, HERE, PLUGIN, sha


def main():
    original = DFPVU / "results/review_system_20261203/quire_cost/run.py"
    spec = importlib.util.spec_from_file_location("original_quire_cost", original)
    quire = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(quire)
    quire.LOCAL = HERE / "local/quire"
    quire.LOGS = HERE / "quire-logs"
    quire.PLUGIN = PLUGIN
    quire.LOCAL.mkdir(parents=True)
    quire.LOGS.mkdir()
    with ThreadPoolExecutor(max_workers=2) as pool:
        mappings = list(pool.map(quire.map_cost, ("Ordered32Accumulator", "Quire512Accumulator")))
    result = {"mapped": mappings, "period_ns": 45, "parasitics": "cell-only, no wire RC",
              "scope": "one update lane and its feedback state",
              "reference_rtl_verification_sha256": sha(original.with_name("verification.json")),
              "mapping_driver_sha256": sha(original)}
    (HERE / "quire-cost.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(mappings, indent=2))


if __name__ == "__main__":
    main()
