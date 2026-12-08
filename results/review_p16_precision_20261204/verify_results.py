#!/usr/bin/env python3
"""Check the stored data, metrics, and es=2 quantizer against a bit encoder."""
import csv
import json
import math
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import torch

from run_precision import HERE, MODELS, SOURCE, VARIANTS, Posit16, positive_posit, sha256, write_json

SOFTPOSIT = HERE.parent / "review_supplement_20261202/local"
BOUNDARY_PROBE = r"""
#include <cstdint>
#include <cstdio>
#include "softposit.h"

int main() {
    for (uint32_t n = 1; n < 0x7fff; ++n) {
        uint32_t midpoint = (n << 16) + 0x8000;
        for (uint32_t raw : {midpoint - 0x100, midpoint, midpoint + 0x100}) {
            for (uint32_t word : {raw, uint32_t(0) - raw}) {
                const posit32_t value{word};
                const uint16_t result = p32_to_pX2(value, 16).v >> 16;
                if (fwrite(&result, sizeof(result), 1, stdout) != 1) return 1;
            }
        }
    }
    return 0;
}
"""


def read_csv(path):
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def verify_encoder():
    archive = SOFTPOSIT / "softposit-native/libsoftposit-ref.a"
    include = SOFTPOSIT / "SoftPosit-rne-corrected/source/include"
    with TemporaryDirectory(prefix="dfpvu-p16-oracle-") as temp:
        source = Path(temp) / "oracle.cpp"
        binary = Path(temp) / "oracle"
        source.write_text("#include <initializer_list>\n" + BOUNDARY_PROBE, encoding="utf-8")
        subprocess.run(["g++", "-std=c++17", "-O2", "-I", str(include), str(source),
                        str(archive), "-lm", "-o", str(binary)], check=True)
        expected = np.frombuffer(subprocess.check_output([str(binary)]), dtype=np.uint16)
    samples = [
        math.copysign(positive_posit((n << 16) + 0x8000 + offset, 32), sign)
        for n in range(1, 0x7fff) for offset in (-0x100, 0, 0x100) for sign in (1, -1)
    ]
    values = torch.tensor(samples, dtype=torch.float32)
    encoder = Posit16("cpu")
    encoder.verify()
    magnitude = encoder.magnitude(values.abs())
    encoded = torch.where(values < 0, -magnitude, magnitude).bitwise_and(0xffff)
    np.testing.assert_array_equal(encoded.numpy(), expected)
    return {"oracle": "SoftPosit p32_to_pX2 with width 16 and es=2", "cases": len(samples),
            "archive_sha256": sha256(archive)}


def verify_metrics(name):
    original_path, count, length = MODELS[name]
    data = HERE / name
    manifest = json.loads((data / "manifest.json").read_text())
    windows = json.loads((data / "windows.json").read_text())
    assert manifest["corpus_sha256"] == windows["corpus_sha256"] == sha256(SOURCE)
    for checkpoint, digest in manifest["checkpoint"]["files"].items():
        assert sha256(original_path / checkpoint) == digest
    assert len(windows["windows"]) == count
    for window in windows["windows"]:
        assert len(window["tokens"]) == length
    for left, right in zip(windows["windows"], windows["windows"][1:]):
        assert left["start"] + length <= right["start"]
    rows, summaries = read_csv(data / "windows.csv"), read_csv(data / "summary.csv")
    assert [row["format"] for row in summaries] == list(VARIANTS)
    base_ppl = float(summaries[0]["ppl"])
    for result in summaries:
        arm = [row for row in rows if row["format"] == result["format"]]
        assert [int(row["window"]) for row in arm] == list(range(count))
        assert all(int(row["tokens"]) == length - 1 for row in arm)
        n = count * (length - 1)
        mean_nll = math.fsum(float(row["nll_sum"]) for row in arm) / n
        expected = {
            "tokens": n,
            "nll": mean_nll,
            "ppl": math.exp(mean_nll),
            "kl_fp32_to_variant": math.fsum(float(row["kl_sum"]) for row in arm) / n,
            "top1_changes": sum(int(row["top1_changes"]) for row in arm),
            "top1_accuracy": sum(int(row["top1_correct"]) for row in arm) / n,
            "ppl_delta_pct": 100 * (math.exp(mean_nll) / base_ppl - 1),
        }
        assert all(math.isclose(float(result[k]), value, rel_tol=1e-13) for k, value in expected.items())
    assert len(rows) == count * len(VARIANTS)
    return {"formats": len(summaries), "windows": count, "tokens_per_format": count * (length - 1)}


if __name__ == "__main__":
    torch.set_num_threads(6)
    report = {"encoder": verify_encoder(), "checkpoints": {name: verify_metrics(name) for name in MODELS}}
    write_json(HERE / "verification.json", report)
    print(json.dumps(report, indent=2))
