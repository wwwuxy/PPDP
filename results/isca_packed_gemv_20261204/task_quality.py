#!/usr/bin/env python3
"""Measure next-token sensitivity with the ordered GEMV semantics in a complete forward pass."""
import argparse
from contextlib import contextmanager
import ctypes as ct
import csv
import json
import math
from pathlib import Path

import numpy as np
import torch
from transformers import AutoModelForCausalLM

from build import HERE, sha
from fixtures import ORACLE, posit16

GPT2 = Path.home() / ".cache/huggingface/hub/models--gpt2/snapshots/607a30d783dfa663caf39e06633721c8d4cfcd7e"
QWEN = HERE.parent / "review_supplement_20261202/local/models/Qwen3-0.6B"
VARIANTS = ("framework", "fp32", "p16", "fp16", "bf16", "int8", "int4")


def make_weights(values, variant):
    if variant == "p16":
        compact, _ = posit16(values)
        return compact.astype("<u4") << 16
    if variant == "fp16":
        return values.astype("<f2").astype("<f4")
    if variant == "bf16":
        raw = values.view("<u4")
        return ((raw + 0x7fff + ((raw >> 16) & 1)) & 0xffff0000).view("<f4")
    if variant == "int8pow2":
        from int8.quantize import quantize

        return quantize(values)[2]
    if variant in ("int8", "int4"):
        bound = 127 if variant == "int8" else 7
        scale = np.max(np.abs(values), axis=1, keepdims=True) / bound
        scale[scale == 0] = 1
        return (np.rint(values / scale).clip(-bound, bound) * scale).astype("<f4")
    assert variant == "fp32"
    return values


class Project:
    def __init__(self, threads):
        self.lib = ct.CDLL(str(ORACLE))
        self.threads = threads
        ptr, integer = ct.c_void_p, ct.c_int
        for function in (self.lib.project_f32, self.lib.project_p32):
            function.argtypes = [ptr, ptr, ptr, integer, integer, integer, integer]
            function.restype = None
        self.lib.encode_p32.argtypes = [ptr, ptr, ct.c_size_t]
        self.lib.encode_p32.restype = None

    def replace(self, weights, bias, variant, counts, name):
        posit = variant == "p16"
        target = self.lib.project_p32 if posit else self.lib.project_f32
        channels, features = weights.shape

        def forward(tensor):
            shape = tensor.shape
            source = np.ascontiguousarray(tensor.reshape(-1, features).float().cpu().numpy())
            tokens = len(source)
            if posit:
                bits = np.empty(source.shape, "<u4")
                self.lib.encode_p32(source.ctypes.data, bits.ctypes.data, bits.size)
                source = bits
            result = np.empty((tokens, channels), "<f4")
            target(source.ctypes.data, weights.ctypes.data, result.ctypes.data,
                   tokens, channels, features, self.threads)
            counts[name] += tokens
            output = torch.from_numpy(result).to(device=tensor.device).reshape(*shape[:-1], channels)
            return output if bias is None else output + bias

        return forward


@contextmanager
def substitute(modules, native, variant, projector, counts):
    originals = {name: mod.forward for name, (mod, _) in modules.items()}
    try:
        for name, (mod, _) in modules.items():
            weights = np.ascontiguousarray(make_weights(native[name], variant))
            mod.forward = projector.replace(weights, mod.bias, variant, counts, name)
        yield
    finally:
        for name, (mod, _) in modules.items():
            mod.forward = originals[name]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=("qwen3", "gpt2"), required=True)
    parser.add_argument("--windows", type=int, default=8)
    parser.add_argument("--length", type=int, default=32)
    parser.add_argument("--threads", type=int, default=6)
    parser.add_argument("--variant", nargs="+", choices=(*VARIANTS, "int8pow2"), default=VARIANTS)
    parser.add_argument("--tag", default="")
    parser.add_argument("--exclude-manifest", type=Path,
                        help="Exclude every window used in the named earlier run")
    cli = parser.parse_args()
    assert "/" not in cli.tag and "fp32" in cli.variant
    checkpoint = QWEN if cli.model == "qwen3" else GPT2
    cohort = HERE.parent / f"review_p16_precision_20261204/{cli.model}/windows.json"
    all_windows = json.loads(cohort.read_text())["windows"]
    excluded = set()
    if cli.exclude_manifest:
        previous = json.loads(cli.exclude_manifest.read_text())
        if previous["window_manifest_sha256"] != sha(cohort):
            parser.error("the exclusion manifest refers to a different window set")
        excluded.update(previous["indices"])
    eligible = [index for index in range(len(all_windows)) if index not in excluded]
    if not 1 <= cli.windows <= len(eligible):
        parser.error("requested windows exceed the number eligible")
    indices = np.array(eligible)[np.linspace(0, len(eligible) - 1, cli.windows, dtype=int)]
    assert len(set(indices)) == cli.windows
    tokens = torch.tensor([all_windows[index]["tokens"][:cli.length] for index in indices])
    assert tuple(tokens.shape) == (cli.windows, cli.length) and cli.length > 1
    torch.set_num_threads(cli.threads)
    net = AutoModelForCausalLM.from_pretrained(checkpoint, dtype=torch.float32, local_files_only=True).eval()
    if cli.model == "gpt2":
        mpl = net.transformer.h[0].mlp
        attn = net.transformer.h[0].attn
        modules = {"mlp.c_fc": (mpl.c_fc, True), "mlp.c_proj": (mpl.c_proj, True),
                   "attn.c_attn": (attn.c_attn, True), "attn.c_proj": (attn.c_proj, True)}
    else:
        layer = net.model.layers[0]
        modules = {f"{group}.{name}": (getattr(getattr(layer, group), name), False)
                   for group, names in (("mlp", ("gate_proj", "up_proj", "down_proj")),
                                        ("self_attn", ("q_proj", "k_proj", "v_proj", "o_proj")))
                   for name in names}
    native = {name: np.ascontiguousarray((mod.weight.T if transposed else mod.weight).detach().numpy())
              for name, (mod, transposed) in modules.items()}
    projector = Project(cli.threads)
    dest = HERE / (f"task-{cli.model}-{cli.tag}" if cli.tag else f"task-{cli.model}")
    dest.mkdir(exist_ok=False)
    reference = None
    summary = []
    with torch.inference_mode():
        for variant in cli.variant:
            counts = dict.fromkeys(modules, 0)
            if variant == "framework":
                hidden = net(input_ids=tokens, use_cache=False).logits
            else:
                with substitute(modules, native, variant, projector, counts):
                    hidden = net(input_ids=tokens, use_cache=False).logits
                assert all(count == tokens.numel() for count in counts.values()), counts
            scores = hidden[:, :-1].contiguous()
            gold = tokens[:, 1:]
            choices = scores.argmax(dim=-1)
            nll = torch.nn.functional.cross_entropy(scores.flatten(0, 1), gold.flatten(),
                                                    reduction="none").reshape_as(gold)
            assert torch.isfinite(nll).all()
            if variant == "fp32":
                reference = choices
            row = {"variant": variant, "labels": gold.numel(), "mean_nll": nll.double().mean().item(),
                   "ppl": math.exp(nll.double().mean().item()), "correct": (choices == gold).sum().item(),
                   "top1_changes_vs_ordered_fp32": (choices != reference).sum().item()
                   if reference is not None else None, "linear_calls_tokens": counts}
            summary.append(row)
            with (dest / f"{variant}-tokens.csv").open("w") as stream:
                writer = csv.writer(stream, lineterminator="\n")
                writer.writerow(("window", "position", "target", "prediction", "negative_log_likelihood"))
                for window in range(cli.windows):
                    for pos in range(cli.length - 1):
                        writer.writerow((int(indices[window]), pos, gold[window, pos].item(),
                                         choices[window, pos].item(), nll[window, pos].item()))
            (dest / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
            print(cli.model, variant, row["ppl"], row["correct"], row["top1_changes_vs_ordered_fp32"],
                  flush=True)
    manifest = {"model": cli.model, "checkpoint": str(checkpoint),
                "checkpoint_sha256": {p.name: sha(p) for p in checkpoint.glob("*.safetensors")},
                "reference_library_sha256": sha(ORACLE), "window_manifest_sha256": sha(cohort),
                "indices": indices.tolist(), "excluded_indices": sorted(excluded),
                "length": cli.length, "modules": list(modules),
                "scope": "First decoder layer projection replacements in a complete forward pass",
                "summary_sha256": sha(dest / "summary.json")}
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    main()
