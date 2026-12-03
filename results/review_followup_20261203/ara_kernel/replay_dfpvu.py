#!/usr/bin/env python3
"""Replay the exact dyadic GEMV operands using the existing DFPVU trace format."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parents[1] / "review_supplement_20261202"
LOCAL = HERE / "local"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    binary = PREVIOUS / "local/followup-division-production/binaries/mac_fixture"
    base = next(x for x in json.loads(
        (PREVIOUS / "followup-division-production-runs.json").read_text())
        if x["case"] == "mac_fixture")
    assert sha(binary) == base["binary_sha256"]
    fixture = LOCAL / "dfpvu-dyadic-gemv"
    fixture.mkdir()
    words = json.loads((HERE / "inputs.json").read_text())["fp32"]
    for source, expected, dest in (
            ("matrix", words["matrix"], "input"),
            ("vector", words["vector"], "weight"),
            ("expected", words["expected"], "output")):
        raw = LOCAL / f"fp32-{source}.bin"
        assert sha(raw) == expected["sha256"]
        shutil.copyfile(raw, fixture / f"gemv.{dest}.f32")
    (fixture / "metadata.json").write_text(json.dumps({
        "format_version": 1, "model": "synthetic signed dyadic GEMV",
        "prompt": "fixed exact-domain test operands", "input_token_ids": list(range(128)),
        "layer_index": 0, "modules": [{
            "name": "gemv", "artifact_prefix": "gemv", "input_shape": [128, 256],
            "weight_shape": [1, 256], "output_shape": [128, 1], "dtype": "float32-le",
            "has_bias": False,
        }],
    }, indent=2) + "\n")
    command = [str(binary), str(fixture), "128", "1", "256"]
    log = HERE / "dfpvu-dyadic-rtl.txt"
    with log.open("x") as stream:
        result = subprocess.run(command, cwd=HERE, stdout=stream,
                                stderr=subprocess.STDOUT, timeout=120)
    record = {"command": command, "exit_code": result.returncode, "binary_sha256": sha(binary),
              "rtl_sha256": base["rtl_sha256"], "reference_manifest_sha256": base["reference_manifest_sha256"],
              "fixture_sha256": {p.name: sha(p) for p in sorted(fixture.iterdir())},
              "log_sha256": sha(log)}
    (HERE / "dfpvu-dyadic-run.json").write_text(json.dumps(record, indent=2) + "\n")
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
