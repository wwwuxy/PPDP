#!/usr/bin/env python3
"""Check the byte counts, source provenance, and saved quality observations."""

import argparse
import hashlib
import json
import math
from pathlib import Path


HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / "review_p16_precision_20261204"


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(root, model):
    folder = root / model
    record = json.loads((folder / "result.json").read_text())
    prior = json.loads((PRIOR / model / "manifest.json").read_text())
    windows = json.loads((folder / "windows.json").read_text())
    assert record["source_checkpoint_sha256"] == prior["checkpoint"]["files"]
    assert record["window_file_sha256"] == sha256(PRIOR / model / "windows.json")
    assert record["corpus_sha256"] == prior["corpus_sha256"]
    count = prior["matrix_values"] + prior["other_values"]
    assert count == record["parameter_count"] == record["roundtrip_checked_parameters"]
    assert set(record["aliases"]) == {"lm_head.weight"}
    for arm, width in (("fp32", 4), ("posit16", 2)):
        result = record[arm]
        path = folder / "local" / result["path"]
        assert path.stat().st_size == result["bytes"] == result["payload_bytes"] + result["header_bytes"]
        assert sha256(path) == result["sha256"]
        assert result["payload_bytes"] == count * width
        cache = record[f"{arm}_kv"]
        assert cache["tensor_bytes"] == cache["storage_bytes"]
        assert sum(entry["bytes"] for entry in cache["entries"]) == cache["storage_bytes"]
        assert sum(row["predictions"] for row in windows[arm]) == record["quality"]["predictions"]
        ppl = math.exp(math.fsum(row["nll"] for row in windows[arm]) / record["quality"]["predictions"])
        assert math.isclose(ppl, record["quality"][f"{arm}_ppl"], rel_tol=1e-12)
    assert record["fp32_kv"] == record["posit16_kv"]
    assert record["quality"]["passes_margins"]
    assert record["quality"]["ppl_upper_percent"] <= 0.5
    assert record["quality"]["accuracy_lower_pp"] >= -1.0
    print(f"{model}: {count:,} parameters and {record['quality']['predictions']:,} predictions verified")
    return {
        "result_sha256": sha256(folder / "result.json"),
        "quality_windows_sha256": sha256(folder / "windows.json"),
        "parameters": count,
        "predictions": record["quality"]["predictions"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-root", type=Path, default=HERE)
    root = parser.parse_args().results_root
    verified = {model: verify(root, model) for model in ("gpt2", "qwen3")}
    (root / "verification.json").write_text(json.dumps(verified, indent=2) + "\n")
