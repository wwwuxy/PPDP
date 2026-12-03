#!/usr/bin/env python3
"""Replay deterministic Qwen next-token tasks with in-model precision substitution."""
from __future__ import annotations

import argparse
import csv
import ctypes as ct
import hashlib
import json
import math
import os
import platform
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer, __version__ as transformers_version

HERE = Path(__file__).resolve().parent
SUPPLEMENT = HERE.parents[1] / "review_supplement_20261202"
WORKSPACE = HERE.parents[3]
MODEL = SUPPLEMENT / "local/models/Qwen3-0.6B"
ACCURACY = SUPPLEMENT / "accuracy"
REF = SUPPLEMENT / "local/SoftPosit-rne-corrected"
LOCAL = HERE / "local"
REVISION = "c1899de289a04d12100db370d81485cdf75e47ca"
CORPORA = ("wikitext2_test", "tinyshakespeare")
SEED, LENGTH = 0x20261203, 96
MODULE_NAMES = ("self_attn.q_proj", "self_attn.k_proj", "self_attn.v_proj", "self_attn.o_proj",
                "mlp.gate_proj", "mlp.up_proj", "mlp.down_proj")
SCOPES = {"down_proj": ("mlp.down_proj",), "layer0_linear": MODULE_NAMES}
VARIANTS = ("fp32", "bf16", "fp16", "e5m2", "int8", "p32_es2")
BINARY_FORMATS = {"bf16": (8, 7), "fp16": (5, 10), "e5m2": (5, 2)}

sys.path.insert(0, str(ACCURACY))
from run_accuracy import binary_round, sha256  # noqa: E402


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n")


def write_csv(path, rows):
    with path.open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def build_kernel():
    archive = ACCURACY / "local/build/libsoftposit-accuracy.a"
    library = LOCAL / "libtask_accuracy.so"
    command = ["g++", "-std=c++17", "-O3", "-fPIC", "-shared", "-fopenmp", "-ffp-contract=off",
               "-frounding-math", "-fno-fast-math", f"-I{REF / 'source/include'}",
               f"-I{REF / 'build/Linux-x86_64-GCC'}", f"-I{REF / 'source/8086-SSE'}",
               str(HERE / "task_kernel.cpp"), str(archive), "-lm", "-o", str(library)]
    with (HERE / "build.log").open("w") as log:
        print(command, file=log, flush=True)
        subprocess.run(command, check=True, stdout=log, stderr=subprocess.STDOUT)
    return library, archive, command


def stratified_windows(ids, low, high, count, rng=None):
    windows = []
    for index in range(count):
        left = low + (high - low) * index // count
        right = low + (high - low) * (index + 1) // count
        assert right - left >= LENGTH
        start = (left + (right - left - LENGTH) // 2 if rng is None
                 else int(rng.integers(left, right - LENGTH + 1)))
        windows.append({"index": index, "start": start, "tokens": ids[start:start + LENGTH]})
    return windows


def load_windows(tokenizer):
    windows = {}
    for i, corpus in enumerate(CORPORA):
        path = WORKSPACE / "data" / f"{corpus}.txt"
        ids = tokenizer(path.read_bytes().decode("utf-8"), add_special_tokens=False,
                        return_attention_mask=False, verbose=False)["input_ids"]
        cut = len(ids) // 10
        windows[corpus] = {"source": str(path.relative_to(WORKSPACE)), "sha256": sha256(path),
                           "token_count": len(ids), "calibration_cutoff": cut, "seed": SEED + i,
                           "calibration": stratified_windows(ids, 0, cut, 4),
                           "evaluation": stratified_windows(ids, cut, len(ids), 8,
                                                            np.random.Generator(np.random.PCG64(SEED + i)))}
    write_json(HERE / "windows.json", windows)
    return windows


def model_forward(model, windows):
    token_ids = torch.tensor([window["tokens"] for window in windows], dtype=torch.long)
    logits = model(input_ids=token_ids, attention_mask=torch.ones_like(token_ids),
                   use_cache=False).logits
    assert logits.dtype == torch.float32 and torch.isfinite(logits).all()
    return token_ids, logits


def scales(model, modules, windows, batch_size):
    activation_max = dict.fromkeys(modules, 0.0)

    def observe(name):
        def capture(_module, args):
            value = args[0].abs().amax().item()
            assert math.isfinite(value)
            activation_max[name] = max(activation_max[name], value)
        return capture

    hooks = [module.register_forward_pre_hook(observe(name)) for name, module in modules.items()]
    try:
        for corpus in CORPORA:
            calibration = windows[corpus]["calibration"]
            for i in range(0, len(calibration), batch_size):
                model_forward(model, calibration[i:i + batch_size])
    finally:
        for hook in hooks:
            hook.remove()
    result = {}
    for name, module in modules.items():
        assert module.bias is None and module.weight.dtype == torch.float32 and activation_max[name] > 0
        weight = module.weight.detach().abs().amax(dim=1).numpy().astype(np.float64)
        result[name] = {"activation": activation_max[name] / 127,
                        "weights": np.where(weight > 0, weight / 127, 1).tolist(),
                        "shape_out_in": list(module.weight.shape)}
    write_json(HERE / "calibration.json", result)
    return result


class Kernel:
    def __init__(self, library, threads):
        self.lib = ct.CDLL(str(library))
        self.threads = threads
        self.lib.encode_p32.argtypes = [ct.c_void_p, ct.c_void_p, ct.c_size_t]
        self.lib.encode_p32.restype = None
        signature = [ct.c_void_p] * 3 + [ct.c_int] * 4
        for project in (self.lib.project_f32, self.lib.project_p32, self.lib.project_i8):
            project.restype = None
        self.lib.project_f32.argtypes = signature
        self.lib.project_p32.argtypes = signature
        self.lib.project_i8.argtypes = signature + [ct.c_double, ct.c_void_p]

    def encode(self, floats):
        bits, inverse = np.unique(floats.view(np.uint32), return_inverse=True)
        words = np.empty_like(bits)
        self.lib.encode_p32(bits.ctypes.data, words.ctypes.data, bits.size)
        return np.ascontiguousarray(words[inverse].reshape(floats.shape))

    def quantize(self, operand, variant, scale):
        assert np.isfinite(operand).all()
        if variant == "fp32":
            return operand, 0
        if variant == "p32_es2":
            return self.encode(operand), 0
        if variant == "int8":
            rounded = np.rint(operand.astype(np.float64) / scale)
            clipped = int(np.count_nonzero(np.abs(rounded) > 127))
            return np.ascontiguousarray(np.clip(rounded, -127, 127).astype(np.int8)), clipped
        converted = binary_round(operand, *BINARY_FORMATS[variant])
        assert np.isfinite(converted).all()
        return converted, 0

    def linear(self, activation, weight, variant, activation_scale, weight_scales):
        tokens, features = activation.shape
        channels = weight.shape[0]
        out = np.empty((tokens, channels), np.float32)
        args = (activation.ctypes.data, weight.ctypes.data, out.ctypes.data,
                tokens, channels, features, self.threads)
        if variant == "p32_es2":
            self.lib.project_p32(*args)
        elif variant == "int8":
            assert features * 127**2 <= np.iinfo(np.int32).max
            self.lib.project_i8(*args, activation_scale, weight_scales.ctypes.data)
        else:
            self.lib.project_f32(*args)
        assert np.isfinite(out).all()
        return out


@contextmanager
def replace_linears(kernel, modules, scale, variant, scope):
    originals = {}
    stats = {}

    def replacement(name, module):
        setting = scale[name]
        sx = setting["activation"]
        sw = np.array(setting["weights"], dtype=np.float64)
        weight, weight_clipped = kernel.quantize(module.weight.detach().numpy(), variant, sw[:, None])
        stat = {"weight_values": int(weight.size), "weight_clipped": weight_clipped,
                "activation_values": 0, "activation_clipped": 0, "calls": 0}
        stats[name] = stat

        def run(x):
            shape = x.shape
            operand = x.detach().contiguous().view(-1, shape[-1]).numpy()
            a, clipped = kernel.quantize(operand, variant, sx)
            out = kernel.linear(a, weight, variant, sx, sw)
            if stat["calls"] == 0:
                idx = [0, weight.shape[0] // 2, weight.shape[0] - 1]
                np.savez(LOCAL / f"kernel-{scope}-{variant}-{name}.npz", x=operand[:3], a=a[:3],
                         w=weight[idx], w_original=module.weight.detach().numpy()[idx],
                         out=out[:3, idx], sx=sx, sw=sw[idx])
            stat["activation_values"] += int(a.size)
            stat["activation_clipped"] += clipped
            stat["calls"] += 1
            return torch.from_numpy(out).reshape(*shape[:-1], weight.shape[0])
        return run

    try:
        for name, module in modules.items():
            originals[name] = module.forward
            module.forward = replacement(name, module)
        yield stats
    finally:
        for name, original in originals.items():
            modules[name].forward = original


def evaluate(model, windows, scope, variant, batch_size):
    rows = []
    for corpus in CORPORA:
        evaluation = windows[corpus]["evaluation"]
        for i in range(0, len(evaluation), batch_size):
            batch = evaluation[i:i + batch_size]
            ids, logits = model_forward(model, batch)
            targets = ids[:, 1:]
            prediction = logits[:, :-1, :].argmax(-1)
            losses = torch.nn.functional.cross_entropy(
                logits[:, :-1, :].to(torch.float64).reshape(-1, logits.shape[-1]),
                targets.reshape(-1), reduction="none").reshape(targets.shape)
            if i == 0:
                np.save(LOCAL / f"logits-{scope}-{variant}-{corpus}.npy", logits[0, 0].numpy())
            for window, target, pred, loss in zip(batch, targets.tolist(), prediction.tolist(), losses.tolist()):
                rows.extend({"scope": scope, "variant": variant, "corpus": corpus,
                             "window": window["index"], "start": window["start"], "position": pos,
                             "target": y, "prediction": y_hat, "nll": value}
                            for pos, (y, y_hat, value) in enumerate(zip(target, pred, loss), 1))
        print(f"{scope} {variant} {corpus}: {len(evaluation) * (LENGTH - 1)} labels", flush=True)
    return rows


def aggregate(rows, scope):
    summary, windows = [], []
    ref = {(row["corpus"], row["window"], row["position"]): row for row in rows if row["variant"] == "fp32"}
    for variant in VARIANTS:
        items = [row for row in rows if row["variant"] == variant]
        for case in (*CORPORA, "pooled"):
            selected = [row for row in items if case == "pooled" or row["corpus"] == case]
            summary.append(metrics(selected, ref, scope, variant, case))
        for corpus in CORPORA:
            for window in range(8):
                selected = [row for row in items if row["corpus"] == corpus and row["window"] == window]
                windows.append({**metrics(selected, ref, scope, variant, corpus), "window": window})
    return summary, windows


def metrics(rows, ref, scope, variant, corpus):
    n = len(rows)
    original = [ref[(r["corpus"], r["window"], r["position"])] for r in rows]
    mean = math.fsum(r["nll"] for r in rows) / n
    correct = sum(r["target"] == r["prediction"] for r in rows)
    ref_correct = sum(r["target"] == r["prediction"] for r in original)
    flips = sum(r["prediction"] != f["prediction"] for r, f in zip(rows, original))
    return {"scope": scope, "variant": variant, "corpus": corpus, "labels": n, "nll": mean,
            "ppl": math.exp(mean), "top1_correct": correct, "top1_accuracy": correct / n,
            "delta_nll_vs_fp32": math.fsum(r["nll"] - f["nll"] for r, f in zip(rows, original)) / n,
            "delta_top1_pp_vs_fp32": 100 * (correct - ref_correct) / n,
            "top1_flips_vs_fp32": flips}


def manifest(args, library, archive, command):
    files = [*(MODEL / name for name in ("config.json", "tokenizer.json", "tokenizer_config.json",
                                        "model.safetensors", "merges.txt", "vocab.json")),
             HERE / "protocol.md", HERE / "task_kernel.cpp", HERE / "run_task_accuracy.py",
             HERE / "windows.json", HERE / "calibration.json", HERE / "build.log", archive, library,
             ACCURACY / "accuracy_kernel.cpp", ACCURACY / "run_accuracy.py", ACCURACY / "build-manifest.json",
             SUPPLEMENT / "reference/reference-validation.json", REF / "dfpvu-reference.json"]
    write_json(HERE / "run-manifest.json", {
        "repository": "Qwen/Qwen3-0.6B", "revision": REVISION,
        "dtype": "torch.float32", "device": "cpu", "attention": "sdpa",
        "torch": torch.__version__, "transformers": transformers_version, "numpy": np.__version__,
        "python": sys.version, "platform": platform.platform(), "args": vars(args),
        "command": [sys.executable, *sys.orig_argv[1:]], "build_command": command,
        "compiler": subprocess.check_output(["g++", "--version"], text=True).splitlines()[0],
        "env": {name: os.environ.get(name) for name in ("OMP_NUM_THREADS", "MKL_NUM_THREADS",
            "OPENBLAS_NUM_THREADS", "HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "PYTHONPATH")},
        "sha256": {str(path.relative_to(WORKSPACE)): sha256(path) for path in files},
    })


@torch.inference_mode()
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", choices=[*SCOPES, "both"], default="both")
    parser.add_argument("--threads", type=int, choices=range(1, 13), default=8)
    parser.add_argument("--batch-size", type=int, choices=(1, 2, 4), default=2)
    args = parser.parse_args()
    torch.set_num_threads(args.threads)
    torch.set_num_interop_threads(1)
    torch.set_default_dtype(torch.float32)
    torch.manual_seed(SEED)
    library, archive, command = build_kernel()
    kernel = Kernel(library, args.threads)
    tokenizer = AutoTokenizer.from_pretrained(MODEL, local_files_only=True)
    windows = load_windows(tokenizer)
    model = AutoModelForCausalLM.from_pretrained(MODEL, local_files_only=True, dtype=torch.float32,
                                                 attn_implementation="sdpa").eval()
    assert all(parameter.dtype == torch.float32 for parameter in model.parameters())
    all_modules = {name: model.model.layers[0].get_submodule(name) for name in MODULE_NAMES}
    scale = scales(model, all_modules, windows, args.batch_size)
    manifest(args, library, archive, command)
    reference = evaluate(model, windows, "framework", "fp32", args.batch_size)
    write_csv(HERE / "framework-tokens.csv", reference)
    for scope in (SCOPES if args.scope == "both" else (args.scope,)):
        rows, stats = [], {}
        modules = {name: all_modules[name] for name in SCOPES[scope]}
        for variant in VARIANTS:
            with replace_linears(kernel, modules, scale, variant, scope) as counts:
                rows.extend(evaluate(model, windows, scope, variant, args.batch_size))
            assert all(d["calls"] == 16 // args.batch_size for d in counts.values())
            stats[variant] = counts
        write_csv(HERE / f"{scope}-tokens.csv", rows)
        write_json(HERE / f"{scope}-projection-counts.json", stats)
        summaries, window_rows = aggregate(rows, scope)
        write_csv(HERE / f"{scope}-summary.csv", summaries)
        write_csv(HERE / f"{scope}-windows.csv", window_rows)
        comparison = [metrics(reference, {(r["corpus"], r["window"], r["position"]): r
                                        for r in rows if r["variant"] == "fp32"},
                              scope, "framework_fp32", "pooled")]
        write_csv(HERE / f"{scope}-framework-control.csv", comparison)
        print(f"{scope} complete: {len(rows)} token-format rows", flush=True)


if __name__ == "__main__":
    main()
