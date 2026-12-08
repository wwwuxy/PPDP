#!/usr/bin/env python3
"""Capture the existing GPT-2 precision cohort's first decoder projection."""
import json
from pathlib import Path

import numpy as np
import torch
from transformers import AutoModelForCausalLM

from build import HERE, sha


def main():
    cohort = HERE.parent / "review_p16_precision_20261204/gpt2/windows.json"
    index = json.loads(cohort.read_text())
    windows = index if isinstance(index, list) else index["windows"]
    tokens = windows[0]["tokens"]
    checkpoint = (Path.home() / ".cache/huggingface/hub/models--gpt2/snapshots"
                  / "607a30d783dfa663caf39e06633721c8d4cfcd7e")
    torch.set_num_threads(4)
    net = AutoModelForCausalLM.from_pretrained(
        checkpoint, dtype=torch.float32, local_files_only=True).eval()
    module = net.transformer.h[0].mlp.c_proj
    activations = []
    hook = module.register_forward_pre_hook(lambda _, args: activations.append(args[0].detach().cpu()))
    with torch.inference_mode():
        net(input_ids=torch.tensor([tokens], dtype=torch.long), use_cache=False)
    hook.remove()
    assert len(activations) == 1
    weights = module.weight.detach().T.float().contiguous().numpy()
    x = activations[0].float().reshape(-1, weights.shape[1]).numpy()
    out = HERE / "local/trace/gpt2"
    out.mkdir(parents=True, exist_ok=False)
    files = {"006_mlp_down_proj.input.f32": x, "006_mlp_down_proj.weight.f32": weights}
    for name, array in files.items():
        np.asarray(array, dtype="<f4").tofile(out / name)
    metadata = {"model": str(checkpoint), "weights_sha256": sha(checkpoint / "model.safetensors"),
                "window_manifest_sha256": sha(cohort), "layer_index": 0, "input_token_ids": tokens,
                "output_semantics": "MLP c_proj without bias",
                "files_sha256": {name: sha(out / name) for name in files},
                "modules": [{"name": "mlp.down_proj", "artifact_prefix": "006_mlp_down_proj",
                             "weight_shape": list(weights.shape), "input_shape": list(x.shape)}]}
    (out / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    print("GPT-2 MLP c_proj", weights.shape, "from", len(tokens), "tokens")


if __name__ == "__main__":
    main()
