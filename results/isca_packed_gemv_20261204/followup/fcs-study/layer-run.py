#!/usr/bin/env python3
"""Replay the existing cached token through the first decoder layer in BF16 and INT8."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import ctypes
import json
import math
from pathlib import Path
import struct
import subprocess
import sys

import numpy as np
import torch
import transformers

STUDY = Path(__file__).resolve().parent
FOLLOWUP = STUDY.parent
EXPERIMENT = FOLLOWUP.parent
sys.dont_write_bytecode = True
sys.path[:0] = [str(FOLLOWUP), str(EXPERIMENT), str(EXPERIMENT / "int8")]

from bench_batch import fixture
from build import sha
from decoder_replay import linears
from fixtures import ORACLE, columns
from int8.quantize import quantize
from measure import pack
from task_quality import GPT2, QWEN

BATCH, INTERVAL, LATENCY, STREAMING = 1, 4, 12, 1
SCHEDULE = (INTERVAL, LATENCY, STREAMING)
COUNTERS = ("cycles", "weight_reads", "scale_reads", "vector_reads", "writes", "mac_groups")
SIMULATORS = {
    "bf16": (
        ("batch1", "local/batch1", "build-batch1.json"),
        ("batch1-fast", "local/batch1-fast", "build-batch1-fast.json"),
    ),
    "int8pow2": (
        ("int8-followup", "int8/local/followup", "int8/build-followup.json"),
        ("int8-original", "int8/local/obj", "int8/build.json"),
    ),
}
SCHEDULER = {
    "p16": "cross-tile prefetch",
    "fp16": "cross-tile prefetch",
    "bf16": "cross-tile prefetch",
    "int8pow2": "tile-local streaming",
    "fp32": "cross-tile prefetch",
}


def file_record(path):
    return {"path": str(path), "sha256": sha(path)}


def archived_file(record):
    path = Path(record["path"])
    assert sha(path) == record["sha256"], path
    return path


def simulator(tag, directory, manifest):
    build = EXPERIMENT / manifest
    runner = EXPERIMENT / directory / "Vcompare_top"
    binary = file_record(runner)
    assert binary["sha256"] == json.loads(build.read_text())["binary_sha256"], runner
    return {"tag": tag, "build": file_record(build), "binary": binary}


def int8_fixture(weights, vector, path, oracle):
    rows, depth = weights.shape
    codes, scales, rounded = quantize(weights)
    expected = columns(oracle, vector[0], rounded, False)[None, :]
    data = pack(codes, scales)
    with path.open("wb") as stream:
        stream.write(struct.pack("<5I", 0x384d4550, rows, depth, 3, 0))
        for payload in data, vector, expected:
            stream.write(payload.tobytes())
    return expected, data.nbytes


def validate(counters, rows, depth, arm, tag=None):
    assert tuple(counters[key] for key in ("interval", "memory_latency", "streaming")) == SCHEDULE
    assert counters["mismatches"] == 0
    scales = rows // 8 if arm == "int8pow2" else 0
    width = {"p16": 2, "fp16": 2, "bf16": 2, "int8pow2": 1, "fp32": 4}[arm]
    assert counters.get("scale_reads", 0) == scales
    assert counters["weight_reads"] * 16 == rows * depth * width + 16 * scales
    assert counters["vector_reads"] * 16 == 4 * depth * BATCH
    assert counters["writes"] * 16 == 4 * rows * BATCH
    assert counters["mac_groups"] * 4 == rows * depth * BATCH
    assert counters["cycles"] == sum(counters[f"{phase}_cycles"] for phase in ("vector", "weight", "write"))
    if tag == "int8-followup":
        assert counters["next_tile_reads"] == counters["next_tile_reads_with_mac"] == 0


def simulate(variant, path, out, arm, rows, depth):
    command = [variant["binary"]["path"], str(path), *(str(i) for i in SCHEDULE)]
    run = subprocess.run(command, capture_output=True, text=True, timeout=900)
    out.write_text(run.stdout + run.stderr)
    run.check_returncode()
    counters = json.loads(run.stdout)
    validate(counters, rows, depth, arm, variant["tag"])
    print(f"{path.stem} {variant['tag']} cycles={counters['cycles']} outputs={rows}", flush=True)
    return {"tag": variant["tag"], "log": file_record(out), "counters": counters}


def replay(net, modules, native, tokens, arm, variants, local, output, pool, oracle):
    prefix = net(input_ids=tokens[:, :32], use_cache=True)
    projections = []

    def substitute(name, module):
        def forward(activation):
            rows, depth = native[name].shape
            assert activation.shape == (BATCH, 1, depth)
            vector = np.ascontiguousarray(activation[:, 0].float().cpu().numpy())
            label = f"{arm}-{name.replace('.', '-')}"
            path = local / f"{label}.bin"
            if arm == "bf16":
                expected, weight_bytes = fixture(native[name], vector, arm, path)
            else:
                expected, weight_bytes = int8_fixture(native[name], vector, path, oracle)
            assert np.isfinite(expected).all()
            futures = [pool.submit(simulate, variant, path, output / f"{label}-{variant['tag']}.log",
                                   arm, rows, depth) for variant in variants]
            simulations = [future.result() for future in futures]
            assert simulations[0]["counters"]["weight_reads"] * 16 == weight_bytes
            agree_on_traffic(simulations)
            projections.append({"name": name, "rows": rows, "depth": depth, "weight_bytes": weight_bytes,
                                "fixture": file_record(path), "simulations": simulations})
            # The driver checks every written word against this array before it is reused.
            result = torch.from_numpy(expected[:, None, :]).to(activation.device)
            return result if module.bias is None else result + module.bias
        return forward

    with ExitStack() as restore:
        for name, (module, _) in modules.items():
            restore.callback(setattr, module, "forward", module.forward)
            module.forward = substitute(name, module)
        logits = net(input_ids=tokens[:, 32:33], past_key_values=prefix.past_key_values,
                     use_cache=True).logits[:, 0]
    assert len(projections) == len(modules) and {p["name"] for p in projections} == set(modules)
    target = tokens[:, 33]
    nll = torch.nn.functional.cross_entropy(logits, target, reduction="none").item()
    return {"arm": arm, "scheduler": SCHEDULER[arm], "target": target.tolist(),
            "predicted": logits.argmax(-1).tolist(), "nll": nll, "perplexity": math.exp(nll),
            "projections": projections}


def agree_on_traffic(simulations):
    for counter in ("weight_reads", "scale_reads", "vector_reads", "writes", "mac_groups"):
        assert len({run["counters"].get(counter, 0) for run in simulations}) == 1, counter


def old_runs(model):
    for arm in ("p16", "fp16", "fp32"):
        folder = f"decoder-{model}" + ("-b1-fp32" if model == "qwen3" and arm == "fp32" else "")
        source = FOLLOWUP / folder / "results.json"
        old = json.loads(source.read_text())
        assert old["model"] == model and old["windows"][0] == 0 and old["prompt_tokens"] == 32
        run, = [run for run in old["runs"] if run["arm"] == arm and run["batch"] == BATCH]
        projections = []
        for p in run["projections"]:
            if p["interval"] != INTERVAL:
                continue
            log = FOLLOWUP / p["log"]
            counters = json.loads(log.read_text())
            assert sha(log) == p["log_sha256"] and all(counters[key] == p[key] for key in counters)
            fixture_name = log.name.removesuffix(f"-i{INTERVAL}.log") + ".bin"
            path = FOLLOWUP / "local" / folder / fixture_name
            assert sha(path) == p["fixture_sha256"], path
            validate(counters, p["m"], p["k"], arm)
            assert counters["next_tile_reads"] > 0
            sim = {"tag": p.get("simulator_tag", "archived-cross-tile"),
                   "log": file_record(log), "counters": counters}
            if "simulator_sha256" in p:
                sim["archived_simulator_sha256"] = p["simulator_sha256"]
            projections.append({"name": p["projection"], "rows": p["m"], "depth": p["k"],
                                "weight_bytes": p["weight_bytes"], "fixture": file_record(path),
                                "simulations": [sim]})
        yield {"arm": arm, "scheduler": SCHEDULER[arm], "target": run["target"],
               "predicted": run["predicted"], "nll": run["nll"][0], "perplexity": run["perplexity"],
               "archived_replay": file_record(source), "projections": projections}


def aggregate(projections):
    summaries = {}
    for p in projections:
        for sim in p["simulations"]:
            totals = summaries.setdefault(sim["tag"], dict.fromkeys(COUNTERS, 0))
            for counter in COUNTERS:
                totals[counter] += sim["counters"].get(counter, 0)
    return summaries


def verify(result):
    for source in result["inputs"].values():
        archived_file(source)
    for variant in result["simulators"]:
        manifest = json.loads(archived_file(variant["build"]).read_text())
        assert sha(archived_file(variant["binary"])) == manifest["binary_sha256"]
    assert len(result["tokens"]) == 34 and result["window_index"] == 0
    assert (result["batch"], result["interval"], result["latency"], result["streaming"]) == (BATCH, *SCHEDULE)
    assert {run["arm"] for run in result["runs"]} == set(SCHEDULER)
    expected_shapes = {(p["name"], p["rows"], p["depth"]) for p in result["runs"][0]["projections"]}
    expected_count = {"gpt2": 4, "qwen3": 7}[result["model"]]
    assert len(expected_shapes) == expected_count
    raw_windows = json.loads(Path(result["inputs"]["windows"]["path"]).read_text())
    assert raw_windows["windows"][result["window_index"]]["tokens"][:34] == result["tokens"]
    first_vectors = []
    for run in result["runs"]:
        arm, projections = run["arm"], run["projections"]
        assert run["target"] == [result["tokens"][-1]]
        assert len(projections) == expected_count
        assert {(p["name"], p["rows"], p["depth"]) for p in projections} == expected_shapes
        if "archived_replay" in run:
            archived_file(run["archived_replay"])
        for p in projections:
            path = archived_file(p["fixture"])
            assert path.stat().st_size == 20 + p["weight_bytes"] + 4 * BATCH * (p["rows"] + p["depth"])
            simulations = p["simulations"]
            if arm in SIMULATORS:
                assert [sim["tag"] for sim in simulations] == [spec[0] for spec in SIMULATORS[arm]]
            agree_on_traffic(simulations)
            for sim in simulations:
                counters = json.loads(archived_file(sim["log"]).read_text())
                assert counters == sim["counters"] and counters["weight_reads"] * 16 == p["weight_bytes"]
                validate(counters, p["rows"], p["depth"], arm, sim["tag"])
        first = projections[0]
        with Path(first["fixture"]["path"]).open("rb") as stream:
            stream.seek(20 + first["weight_bytes"])
            first_vectors.append((first["name"], stream.read(4 * BATCH * first["depth"])))
        assert aggregate(projections) == run["totals"]
    assert all(vector == first_vectors[0] for vector in first_vectors)
    for run in result["runs"]:
        print(result["model"], run["arm"], json.dumps(run["totals"], sort_keys=True), flush=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("model", choices=("gpt2", "qwen3"))
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    output = STUDY / f"layer-{args.model}"
    manifest = output / "results.json"
    if args.verify:
        verify(json.loads(manifest.read_text()))
        return

    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    output.mkdir(exist_ok=True)
    local = STUDY / "local" / output.name
    local.mkdir(parents=True, exist_ok=True)
    checkpoint = GPT2 if args.model == "gpt2" else QWEN
    windows = EXPERIMENT.parent / f"review_p16_precision_20261204/{args.model}/windows.json"
    tokens = json.loads(windows.read_text())["windows"][0]["tokens"][:34]
    assert len(tokens) == 34
    net = transformers.AutoModelForCausalLM.from_pretrained(checkpoint, dtype=torch.float32,
                                                             local_files_only=True).eval()
    modules = linears(net, args.model)
    native = {name: np.ascontiguousarray((module.weight.T if transposed else module.weight).detach().numpy())
              for name, (module, transposed) in modules.items()}
    variants = {arm: [simulator(*spec) for spec in specs] for arm, specs in SIMULATORS.items()}
    sources = {"replay": Path(__file__).resolve(), "original_decoder_replay": FOLLOWUP / "decoder_replay.py",
               "bf16_fixture": FOLLOWUP / "bench_batch.py", "int8_fixture": EXPERIMENT / "int8/measure.py",
               "int8_quantizer": EXPERIMENT / "int8/quantize.py", "oracle_wrapper": EXPERIMENT / "fixtures.py",
               "oracle": ORACLE, "windows": windows, "weights": checkpoint / "model.safetensors",
               "config": checkpoint / "config.json"}
    result = {"model": args.model, "window_index": 0, "prompt_tokens": 32, "tokens": tokens,
              "batch": BATCH, "interval": INTERVAL, "latency": LATENCY, "streaming": STREAMING,
              "scope": "FP32 cached prompt; all first-layer linear projections on the next token; other operations on CPU",
              "versions": {"torch": torch.__version__, "numpy": np.__version__, "transformers": transformers.__version__},
              "inputs": {name: file_record(path) for name, path in sources.items()},
              "simulators": [variant for values in variants.values() for variant in values],
              "runs": list(old_runs(args.model))}
    with torch.inference_mode(), ThreadPoolExecutor(max_workers=2) as pool:
        oracle = ctypes.CDLL(str(ORACLE))
        for arm, builds in variants.items():
            result["runs"].append(replay(net, modules, native, torch.tensor([tokens]), arm, builds,
                                         local, output, pool, oracle))
    for run in result["runs"]:
        run["totals"] = aggregate(run["projections"])
    verify(result)
    manifest.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
