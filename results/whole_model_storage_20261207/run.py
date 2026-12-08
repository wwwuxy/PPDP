#!/usr/bin/env python3
"""Write and round-trip whole-model FP32 and Posit16 parameter packages."""

import argparse
import json
import math
from pathlib import Path
import sys

import numpy as np
import torch
import transformers
from safetensors import safe_open
from safetensors.torch import save_file
from transformers import AutoModelForCausalLM


HERE = Path(__file__).resolve().parent
PRECISION = HERE.parent / "review_p16_precision_20261204"
sys.path.insert(0, str(PRECISION))
from run_precision import MODELS, SOURCE, WEIGHT_CHUNK, Posit16, kl_sum, sha256, write_json


def encode_tensor(original, codec):
    encoded = torch.empty_like(original, dtype=torch.uint16)
    source = original.flatten()
    target = encoded.flatten()
    for start in range(0, source.numel(), WEIGHT_CHUNK):
        stop = start + WEIGHT_CHUNK
        values = source[start:stop].to(codec.values.device)
        assert torch.isfinite(values).all().item()
        magnitude = codec.magnitude(values.abs())
        signed = torch.where(values < 0, -magnitude, magnitude)
        target[start:stop].copy_(signed.to(torch.int16).view(torch.uint16))
    return encoded


def decode(words, codec):
    signed = words.view(torch.int16).to(device=codec.values.device, dtype=torch.int32)
    magnitude = codec.values[signed.abs()]
    return torch.where(signed < 0, -magnitude, magnitude)


def inspect_file(path, params, storage_dtype, bytes_per_value):
    with path.open("rb") as stream:
        header_size = int.from_bytes(stream.read(8), "little")
        header = json.loads(stream.read(header_size))
    assert set(header) - {"__metadata__"} == set(params)
    spans = []
    for name, param in params.items():
        info = header[name]
        assert info["dtype"] == storage_dtype and info["shape"] == list(param.shape), name
        start, stop = info["data_offsets"]
        assert stop - start == param.numel() * bytes_per_value, name
        spans.append((start, stop))
    payload = 0
    for start, stop in sorted(spans):
        assert start == payload
        payload = stop
    assert path.stat().st_size == 8 + header_size + payload
    return {
        "path": path.name, "bytes": path.stat().st_size, "payload_bytes": payload,
        "header_bytes": 8 + header_size, "sha256": sha256(path),
        "tensors": len(params),
    }


def load_parameters(path, params, codec=None, baseline=None):
    with safe_open(path, framework="pt", device="cpu") as archive:
        for name, target in params.items():
            stored = archive.get_tensor(name)
            if codec is None:
                target.copy_(stored)
                continue
            source = baseline.get_tensor(name).flatten()
            words = stored.flatten()
            output = target.flatten()
            for start in range(0, words.numel(), WEIGHT_CHUNK):
                stop = start + WEIGHT_CHUNK
                decoded = decode(words[start:stop], codec)
                expected = codec.round(source[start:stop].to(codec.values.device))
                assert torch.equal(decoded, expected), (name, start)
                output[start:stop].copy_(decoded)


def cache_storage(model, tokens, device):
    prompt = torch.tensor([tokens[:128]], dtype=torch.long, device=device)
    output = model(input_ids=prompt, use_cache=True, logits_to_keep=1)
    layers = output.past_key_values.layers
    entries = []
    storage = {}
    for layer in layers:
        for tensor in (layer.keys, layer.values):
            assert tensor.dtype == torch.float32 and tensor.shape[-2] == 128
            backing = tensor.untyped_storage()
            storage[backing.data_ptr()] = backing.nbytes()
            entries.append({"shape": list(tensor.shape), "bytes": tensor.numel() * tensor.element_size()})
    assert entries
    return {"batch": 1, "prompt_tokens": 128, "dtype": "float32",
            "layers": len(layers), "tensor_bytes": sum(r["bytes"] for r in entries),
            "storage_bytes": sum(storage.values()), "entries": entries}


def quality(model, windows, device, reference=None):
    rows, comparisons = [], []
    for i, window in enumerate(windows):
        ids = torch.tensor([window["tokens"]], dtype=torch.long, device=device)
        targets = ids[0, 1:]
        logits = model(input_ids=ids, use_cache=False).logits[0, :-1]
        assert logits.dtype == torch.float32
        probs = logits.log_softmax(dim=-1)
        top1 = logits.argmax(dim=-1)
        if reference is None:
            comparisons.append((probs.cpu(), top1.cpu()))
            kl, changed = 0.0, 0
        else:
            ref_probs, ref_choices = reference[i]
            kl = kl_sum(ref_probs.to(device), probs)
            changed = (top1 != ref_choices.to(device)).sum().item()
        rows.append({
            "window": i, "predictions": targets.numel(),
            "nll": -probs.gather(1, targets[:, None]).sum(dtype=torch.float64).item(),
            "top1_correct": (top1 == targets).sum().item(),
            "top1_changes": changed, "kl": kl,
        })
    return rows, comparisons


def compare(reference, packed):
    counts = np.array([r["predictions"] for r in reference])
    assert np.array_equal(counts, [r["predictions"] for r in packed])
    predictions = int(counts.sum())
    nll = np.array([r["nll"] for r in packed]) - np.array([r["nll"] for r in reference])
    accuracy = np.array([r["top1_correct"] for r in packed]) - np.array([r["top1_correct"] for r in reference])
    draws = np.random.default_rng(20261207).integers(len(counts), size=(100_000, len(counts)))
    denominators = counts[draws].sum(axis=1)
    upper = float(np.percentile(100 * np.expm1(nll[draws].sum(axis=1) / denominators), 97.5))
    lower = float(np.percentile(100 * accuracy[draws].sum(axis=1) / denominators, 2.5))
    return {
        "predictions": predictions,
        "fp32_ppl": math.exp(math.fsum(r["nll"] for r in reference) / predictions),
        "posit16_ppl": math.exp(math.fsum(r["nll"] for r in packed) / predictions),
        "ppl_change_percent": 100 * math.expm1(float(nll.sum()) / predictions),
        "ppl_upper_percent": upper, "accuracy_change_pp": 100 * int(accuracy.sum()) / predictions,
        "accuracy_lower_pp": lower, "passes_margins": upper <= 0.5 and lower >= -1.0,
        "top1_changes": sum(r["top1_changes"] for r in packed),
        "mean_kl": math.fsum(r["kl"] for r in packed) / predictions,
    }


@torch.inference_mode()
def run(model_name, device, threads, output):
    source, _, _ = MODELS[model_name]
    output.mkdir(parents=True, exist_ok=False)
    local = output / "local"
    local.mkdir()
    window_file = PRECISION / model_name / "windows.json"
    tokens = json.loads(window_file.read_text())
    assert sha256(SOURCE) == tokens["corpus_sha256"]
    windows = tokens["windows"]
    torch.manual_seed(0)
    torch.set_num_threads(threads)
    torch.set_float32_matmul_precision("highest")
    model = AutoModelForCausalLM.from_pretrained(
        source, local_files_only=True, dtype=torch.float32, attn_implementation="eager",
    ).eval()
    params = dict(model.named_parameters())
    names_by_id = {id(p): name for name, p in params.items()}
    aliases = {name: names_by_id[id(p)] for name, p in model.named_parameters(remove_duplicate=False)
               if name not in params}
    metadata = {"aliases": json.dumps(aliases, sort_keys=True)}
    originals = {name: p.detach().contiguous() for name, p in params.items()}
    assert all(t.dtype == torch.float32 for t in originals.values())
    fp_path = local / "parameters-fp32.safetensors"
    packed_path = local / "parameters-posit16.safetensors"
    save_file(originals, fp_path, metadata=dict(metadata, storage="fp32"))
    fp_file = inspect_file(fp_path, params, "F32", 4)
    print(f"{model_name} FP32 checkpoint {fp_file['bytes']:,} bytes", flush=True)
    codec = Posit16(device)
    codec.verify()
    packed = {name: encode_tensor(tensor, codec) for name, tensor in originals.items()}
    save_file(packed, packed_path, metadata=dict(metadata, storage="posit16", es="2"))
    posit_file = inspect_file(packed_path, params, "U16", 2)
    assert posit_file["payload_bytes"] * 2 == fp_file["payload_bytes"]
    print(f"{model_name} packed checkpoint {posit_file['bytes']:,} bytes", flush=True)
    del packed, originals

    model.to(device)
    params = dict(model.named_parameters())
    for alias, target in aliases.items():
        assert model.get_parameter(alias) is params[target]
    load_parameters(fp_path, params)
    fp_cache = cache_storage(model, windows[0]["tokens"], device)
    fp_rows, reference = quality(model, windows, device)
    print(f"{model_name} completed FP32 software forward", flush=True)
    with safe_open(fp_path, framework="pt", device="cpu") as baseline:
        load_parameters(packed_path, params, codec=codec, baseline=baseline)
    posit_cache = cache_storage(model, windows[0]["tokens"], device)
    assert fp_cache == posit_cache, "A weight-only format must preserve the measured cache shape"
    posit_rows, _ = quality(model, windows, device, reference)
    summary = {
        "model": model_name, "checkpoint": str(source.resolve()),
        "source_file_bytes": sum(p.stat().st_size for p in source.glob("*.safetensors")),
        "source_checkpoint_sha256": {p.name: sha256(p) for p in source.glob("*.safetensors")},
        "device": torch.cuda.get_device_name(device) if device.type == "cuda" else "cpu",
        "torch": torch.__version__, "transformers": transformers.__version__,
        "threads": threads, "aliases": aliases, "parameter_count": sum(p.numel() for p in params.values()),
        "window_file_sha256": sha256(window_file), "corpus_sha256": tokens["corpus_sha256"],
        "roundtrip_checked_parameters": sum(p.numel() for p in params.values()),
        "fp32": fp_file, "posit16": posit_file, "fp32_kv": fp_cache, "posit16_kv": posit_cache,
        "quality": compare(fp_rows, posit_rows),
    }
    write_json(output / "result.json", summary)
    write_json(output / "windows.json", {"fp32": fp_rows, "posit16": posit_rows})
    print(json.dumps(summary["quality"]), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("model", choices=MODELS)
    parser.add_argument("--device", type=torch.device, default=torch.device("cuda"))
    parser.add_argument("--threads", type=int, default=8)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    run(args.model, args.device, args.threads, args.output or HERE / args.model)
