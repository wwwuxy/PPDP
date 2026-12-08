#!/usr/bin/env python3
"""Evaluate exact es=2 Posit16 weight-only rounding on cached language models."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import platform
from pathlib import Path

import torch
import transformers
from safetensors import safe_open
from transformers import AutoModelForCausalLM, AutoTokenizer

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[2]
SOURCE = WORKSPACE / "data/wikitext2_test.txt"
QWEN = HERE.parent / "review_supplement_20261202/local/models/Qwen3-0.6B"
GPT2 = (Path.home() / ".cache/huggingface/hub/models--gpt2/snapshots"
        / "607a30d783dfa663caf39e06633721c8d4cfcd7e")
MODELS = {"gpt2": (GPT2, 32, 256), "qwen3": (QWEN, 16, 128)}
VARIANTS = ("fp32", "posit16_es2", "fp16", "bf16")
MAX_POSIT = 0x7FFF
WEIGHT_CHUNK = 1 << 21


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def positive_posit(code, width):
    if code == 0:
        return 0.0
    bit = width - 2
    regime_bit = (code >> bit) & 1
    run = 0
    while bit >= 0 and ((code >> bit) & 1) == regime_bit:
        run += 1
        bit -= 1
    regime = run - 1 if regime_bit else -run
    bit -= 1  # regime terminator
    exponent = 0
    for _ in range(2):
        exponent = (exponent << 1) | (((code >> bit) & 1) if bit >= 0 else 0)
        bit -= 1
    fraction = (code & ((1 << (bit + 1)) - 1)) / (1 << (bit + 1)) if bit >= 0 else 0.0
    return math.ldexp(1.0 + fraction, 4 * regime + exponent)


class Posit16:
    def __init__(self, device):
        values = [positive_posit(raw, 16) for raw in range(MAX_POSIT + 1)]
        thresholds = [positive_posit((raw << 1) | 1, 17) for raw in range(1, MAX_POSIT)]
        self.thresholds = torch.tensor(thresholds, dtype=torch.float32, device=device)
        self.values = torch.tensor(values, dtype=torch.float32, device=device)

    def magnitude(self, absolute):
        at_or_below = torch.searchsorted(self.thresholds, absolute.contiguous(), out_int32=True)
        lower = at_or_below + 1
        threshold = self.thresholds[at_or_below.clamp_max(MAX_POSIT - 2)]
        rounds_up = (lower < MAX_POSIT) & (absolute == threshold) & ((lower & 1) == 1)
        return torch.where(absolute == 0, 0, lower + rounds_up.to(torch.int32))

    def round(self, values):
        magnitude = self.values[self.magnitude(values.abs())]
        return torch.copysign(magnitude, values)

    def verify(self):
        device = self.values.device
        left = torch.arange(1, MAX_POSIT, device=device, dtype=torch.int32)
        thresholds = self.thresholds
        below = torch.nextafter(thresholds, torch.zeros_like(thresholds))
        above = torch.nextafter(thresholds, torch.full_like(thresholds, math.inf))
        assert torch.equal(self.magnitude(below), left)
        assert torch.equal(self.magnitude(thresholds), left + (left & 1))
        assert torch.equal(self.magnitude(above), left + 1)
        assert torch.equal(self.magnitude(self.values), torch.arange(MAX_POSIT + 1, device=device))
        assert self.values[0x4000].item() == 1
        assert self.values[0x6000].item() == 16
        assert self.values[1].item() == 2**-56 and self.values[-1].item() == 2**56
        assert self.round(torch.tensor([-16.0, 0.0, 16.0], device=device)).tolist() == [-16.0, 0.0, 16.0]


def make_windows(tokenizer, count, length):
    tokens = tokenizer(SOURCE.read_text(encoding="utf-8"), add_special_tokens=False,
                       verbose=False)["input_ids"]
    stride = len(tokens) // count
    assert stride >= length
    starts = [i * stride + (stride - length) // 2 for i in range(count)]
    windows = [{"start": start, "tokens": tokens[start:start + length]} for start in starts]
    return len(tokens), windows


def checkpoint_info(model_path):
    weights = sorted(model_path.glob("*.safetensors"))
    assert weights, model_path
    families = {}
    for path in weights:
        with safe_open(path, framework="pt", device="cpu") as fp:
            for key in fp.keys():
                tensor = fp.get_slice(key)
                dtype = tensor.get_dtype()
                families[dtype] = families.get(dtype, 0) + math.prod(tensor.get_shape())
    return {"files": {path.name: sha256(path) for path in weights}, "source_values_by_dtype": families}


def set_weights(params, originals, variant, posit):
    if variant == "fp32":
        return 0.0
    dtype = {"fp16": torch.float16, "bf16": torch.bfloat16}.get(variant)
    squared_error = 0.0
    energy = 0.0
    for name, param in params.items():
        target = param.detach().view(-1)
        original = originals[name]
        for start in range(0, original.numel(), WEIGHT_CHUNK):
            stop = min(start + WEIGHT_CHUNK, original.numel())
            source = original[start:stop].to(device=param.device)
            rounded = posit.round(source) if dtype is None else source.to(dtype).float()
            target[start:stop].copy_(rounded)
            squared_error += (rounded - source).square().sum(dtype=torch.float64).item()
            energy += source.square().sum(dtype=torch.float64).item()
    return math.sqrt(squared_error / energy)


def kl_sum(reference, current):
    # Use exp(delta) - 1 - delta for small, nonnegative terms. The first
    # two exp terms sum to zero for normalized distributions.
    delta = current - reference
    small_term = delta.square() * (0.5 + delta / 6)
    term = torch.where(delta.abs() < 1e-3, small_term, torch.expm1(delta) - delta).clamp_min(0)
    return (reference.exp() * term).sum(dtype=torch.float64).item()


@torch.inference_mode()
def evaluate(args):
    path, count, length = MODELS[args.model]
    output = args.output if args.output is not None else HERE / args.model
    output.mkdir(exist_ok=False)
    device = torch.device(args.device)
    torch.manual_seed(0)
    torch.set_num_threads(args.threads)
    torch.set_float32_matmul_precision("highest")
    if device.type == "cuda":
        torch.cuda.manual_seed_all(0)
    tokenizer = AutoTokenizer.from_pretrained(path, local_files_only=True)
    token_count, windows = make_windows(tokenizer, count, length)
    write_json(output / "windows.json", {
        "corpus_sha256": sha256(SOURCE), "token_count": token_count, "windows": windows,
    })
    provenance = checkpoint_info(path)
    model = AutoModelForCausalLM.from_pretrained(
        path, local_files_only=True, dtype=torch.float32, attn_implementation="eager"
    ).eval().to(device)
    params = {name: tensor for name, tensor in model.named_parameters() if tensor.ndim == 2}
    originals = {key: value.detach().cpu().contiguous().view(-1).clone() for key, value in params.items()}
    posit = Posit16(device)
    posit.verify()
    metadata = {
        "model": args.model, "model_path": str(path.resolve()), "checkpoint": provenance,
        "corpus": str(SOURCE.relative_to(WORKSPACE)), "corpus_sha256": sha256(SOURCE),
        "torch": torch.__version__, "transformers": transformers.__version__,
        "device": torch.cuda.get_device_name(device) if device.type == "cuda" else platform.machine(),
        "threads": args.threads, "format": "Posit16(es=2), U1 ties-to-even, nonzero minpos floor",
        "matrix_values": sum(value.numel() for value in params.values()),
        "other_values": sum(p.numel() for p in model.parameters()) - sum(p.numel() for p in params.values()),
        "rounded_tensors": list(params), "window_count": count, "window_length": length,
        "threshold_checks": 3 * (MAX_POSIT - 1), "forward_dtype": "float32",
    }
    write_json(output / "manifest.json", metadata)
    print(f"{args.model} {metadata['device']} {count}×{length} {metadata['checkpoint']['source_values_by_dtype']}",
          flush=True)

    rows, summary = [], []
    reference_windows = []
    for variant in VARIANTS:
        weight_nrmse = set_weights(params, originals, variant, posit)
        first = len(rows)
        for window_index, window in enumerate(windows):
            ids = torch.tensor([window["tokens"]], dtype=torch.long, device=device)
            logits = model(input_ids=ids, use_cache=False).logits[0, :-1]
            assert logits.dtype == torch.float32
            log_probs = torch.log_softmax(logits, dim=-1)
            targets = ids[0, 1:]
            choices = logits.argmax(dim=-1)
            if variant == "fp32":
                reference_windows.append((log_probs.cpu(), choices.cpu()))
                kl, changes = 0.0, 0
            else:
                ref_log_probs, ref_choices = reference_windows[window_index]
                kl = kl_sum(ref_log_probs.to(device), log_probs)
                changes = (choices != ref_choices.to(device)).sum().item()
            row = {
                "format": variant, "window": window_index, "tokens": targets.numel(),
                "nll_sum": -log_probs.gather(1, targets[:, None]).sum(dtype=torch.float64).item(),
                "kl_sum": kl, "top1_changes": changes,
                "top1_correct": (choices == targets).sum().item(),
            }
            assert math.isfinite(row["nll_sum"]) and math.isfinite(kl) and kl >= 0
            rows.append(row)
            del logits, log_probs
        arm = rows[first:]
        n = sum(r["tokens"] for r in arm)
        nll = math.fsum(r["nll_sum"] for r in arm) / n
        summary.append({
            "format": variant, "tokens": n, "nll": nll, "ppl": math.exp(nll),
            "kl_fp32_to_variant": math.fsum(r["kl_sum"] for r in arm) / n,
            "top1_changes": sum(r["top1_changes"] for r in arm),
            "top1_accuracy": sum(r["top1_correct"] for r in arm) / n,
            "weight_nrmse": weight_nrmse,
        })
        print(json.dumps(summary[-1]), flush=True)
    for row in summary:
        row["ppl_delta_pct"] = 100.0 * (row["ppl"] / summary[0]["ppl"] - 1.0)
    for name, table in (("windows.csv", rows), ("summary.csv", summary)):
        with (output / name).open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=table[0].keys())
            writer.writeheader()
            writer.writerows(table)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("model", choices=MODELS)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cuda")
    parser.add_argument("--threads", type=int, default=8)
    parser.add_argument("--output", type=Path, help="Write a new result directory at this path")
    evaluate(parser.parse_args())
