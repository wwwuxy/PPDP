#!/usr/bin/env python3
"""Check existing Posit hardware on the new FP32-forward accuracy inputs."""
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]


def main():
    for profile in ("qwen3-0.6b", "gemma3-1b", "phi4-mini"):
        source = OUT / "accuracy/local/trace-float32" / profile
        target = OUT / "local/traces" / f"{profile}-projection-float32"
        metadata = json.loads((source / "metadata.json").read_text())
        selected = [m for m in metadata["modules"]
                    if m["name"] in ("self_attn.q_proj", "self_attn.qkv_proj")]
        assert len(selected) == 1, selected
        subset = copy.deepcopy(metadata)
        subset["modules"] = selected
        subset["linear_module_scope"] = "explicit-subset"
        subset.pop("add_operations", None)
        provenance = json.loads((source / "reference-provenance.json").read_text())
        provenance["modules"] = [m for m in provenance["modules"]
                                  if m["name"] == selected[0]["name"]]
        provenance.pop("add_operations", None)
        provenance["subset_parent_metadata_sha256"] = hashlib.sha256((source / "metadata.json").read_bytes()).hexdigest()
        target.mkdir(parents=True, exist_ok=True)
        for name, data in (("metadata.json", subset), ("reference-provenance.json", provenance)):
            text = json.dumps(data, indent=2, sort_keys=True) + "\n"
            path = target / name
            if path.exists():
                assert path.read_text() == text, f"changed subset: {path}"
            else:
                path.write_text(text)
        for tensor in ("input", "weight", "output"):
            name = f"{selected[0]['artifact_prefix']}.{tensor}.f32"
            path = target / name
            if not path.exists():
                path.hardlink_to(source / name)
            assert path.stat().st_ino == (source / name).stat().st_ino
        command = [sys.executable, str(ROOT / "tools/run_review_correctness.py"),
                   "--phase", f"{profile}-fp32-input", "--profile", profile,
                   "--trace-root", str(source), "--matrix-trace-root", str(target),
                   "--softposit-root", str(OUT / "local/SoftPosit-rne-corrected"),
                   "--verilator", str(ROOT.parent / "software/verilator_src/bin/verilator"),
                   "--suites", "trace_direct", "trace_matrix", "trace_long_k"]
        print(json.dumps(command), flush=True)
        # The runner rebuilds one shared temporary archive; profiles are sequential.
        result = subprocess.run(command, cwd=ROOT)
        if result.returncode:
            raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
