#!/usr/bin/env python3
"""Compose checked RTL linear projections in a real cached decoder step."""
import argparse
from contextlib import ExitStack
import json
import math

import numpy as np
import torch
from transformers import AutoModelForCausalLM

from bench_batch import HERE, fixture, measure
from task_quality import GPT2, QWEN


def linears(net, model):
    if model == "gpt2":
        layer = net.transformer.h[0]
        return {f"{group}.{name}": (getattr(getattr(layer, group), name), True)
                for group, names in (("mlp", ("c_fc", "c_proj")), ("attn", ("c_attn", "c_proj")))
                for name in names}
    layer = net.model.layers[0]
    return {f"{group}.{name}": (getattr(getattr(layer, group), name), False)
            for group, names in (("mlp", ("gate_proj", "up_proj", "down_proj")),
                                 ("self_attn", ("q_proj", "k_proj", "v_proj", "o_proj")))
            for name in names}


def replay(net, modules, native, tokens, batch, arm, intervals, local, logs, simulator_suffix):
    # Each arm begins with a fresh FP32 cache for the same 32-token prompt.
    prefix = net(input_ids=tokens[:, :32], use_cache=True)
    records = []

    def substitute(name, mod):
        def forward(activation):
            assert activation.shape[:2] == (batch, 1)
            source = np.ascontiguousarray(activation[:, 0].float().cpu().numpy())
            w = native[name]
            label = f"b{batch}-{arm}-{name.replace('.', '-')}"
            path = local / f"{label}.bin"
            expected, weight_bytes = fixture(w, source, arm, path)
            for interval in intervals:
                values = measure(path, *w.shape, batch, arm, weight_bytes, interval, 12,
                                 logs / f"{label}-i{interval}.log", simulator_suffix)
                records.append(dict(projection=name, **values))
            # The simulator checks every output bit against these words. Reuse
            # that identical tensor for the next operation in the actual model.
            output = torch.from_numpy(expected[:, None, :]).to(activation.device)
            return output if mod.bias is None else output + mod.bias

        return forward

    with ExitStack() as stack:
        for name, (mod, _) in modules.items():
            stack.callback(setattr, mod, "forward", mod.forward)
            mod.forward = substitute(name, mod)
        logits = net(input_ids=tokens[:, 32:33], past_key_values=prefix.past_key_values,
                     use_cache=True).logits[:, 0]
    assert len(records) == len(modules) * len(intervals)
    target = tokens[:, 33]
    nll = torch.nn.functional.cross_entropy(logits, target, reduction="none").tolist()
    return dict(batch=batch, arm=arm, target=target.tolist(), predicted=logits.argmax(-1).tolist(),
                nll=nll, perplexity=math.exp(sum(nll) / batch), projections=records)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, choices=("qwen3", "gpt2"))
    parser.add_argument("--arm", nargs="+", choices=("p16", "fp16", "bf16", "fp32"),
                        default=("p16", "fp16", "fp32"))
    parser.add_argument("--batch", type=int, nargs="+", choices=(1, 2, 4), default=(1, 2, 4))
    parser.add_argument("--interval", type=int, nargs="+", default=(1, 4))
    parser.add_argument("--tag", default="")
    parser.add_argument("--fast-simulator", action="store_true")
    args = parser.parse_args()
    torch.set_num_threads(4)
    checkpoint = QWEN if args.model == "qwen3" else GPT2
    windows = HERE.parent.parent / f"review_p16_precision_20261204/{args.model}/windows.json"
    items = json.loads(windows.read_text())["windows"]
    indices = [0, 1, 2, 3]
    tokens = torch.tensor([items[index]["tokens"][:34] for index in indices])
    net = AutoModelForCausalLM.from_pretrained(checkpoint, dtype=torch.float32, local_files_only=True).eval()
    modules = linears(net, args.model)
    native = {name: np.ascontiguousarray((mod.weight.T if transposed else mod.weight).detach().numpy())
              for name, (mod, transposed) in modules.items()}
    assert "/" not in args.tag
    dest = HERE / f"decoder-{args.model}{'-' + args.tag if args.tag else ''}"
    dest.mkdir(exist_ok=True)
    local = HERE / "local" / dest.name
    local.mkdir(parents=True, exist_ok=True)
    result = dict(model=args.model, windows=indices, prompt_tokens=32,
                  scope="cold projection calls in the first cached decoder layer; remaining operations on host",
                  runs=[])
    with torch.inference_mode():
        for batch in args.batch:
            for arm in args.arm:
                record = replay(net, modules, native, tokens[:batch], batch, arm, args.interval, local, dest,
                                "-fast" if args.fast_simulator else "")
                result["runs"].append(record)
                (dest / "results.json").write_text(json.dumps(result, indent=2) + "\n")
                print(args.model, batch, arm, record["predicted"],
                      [sum(p["cycles"] for p in record["projections"] if p["interval"] == i)
                       for i in args.interval], flush=True)


if __name__ == "__main__":
    main()
