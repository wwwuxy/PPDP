#!/usr/bin/env python3
"""Score fixed single-token multiple-choice continuations for six formats."""
import json
import math
from pathlib import Path
import sys

import numpy as np
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

from run import HERE, LIBRARY, LOCAL, MODEL, MODULE, REVISION, SCOPE, WORKSPACE, digest, task


SOURCE = WORKSPACE / "data/mmlu/mmlu_16subj.json"
SUBJECTS = ("astronomy", "conceptual_physics", "formal_logic", "high_school_geography")
LETTERS = "ABCD"
ARTIFACT = LOCAL / "mmlu"
THREADS = 6
BATCH_SIZE = 2


def examples(tokenizer):
    data = json.loads(SOURCE.read_text())
    samples = []
    for subject_index, subject in enumerate(SUBJECTS):
        indices = [i for i, item in enumerate(data) if item["subject"] == subject]
        rng = np.random.Generator(np.random.PCG64(task.SEED + subject_index))
        for index in sorted(map(int, rng.choice(indices, size=12, replace=False))):
            item = data[index]
            assert len(item["choices"]) == len(LETTERS) and 0 <= item["answer"] < len(LETTERS)
            options = "\n".join(f"{letter}. {choice}" for letter, choice in zip(LETTERS, item["choices"]))
            prompt = f"Question: {item['question']}\n{options}\nAnswer:"
            ids = tokenizer.encode(prompt, add_special_tokens=False)
            append_ids = [tokenizer.encode(f"{prompt} {letter}", add_special_tokens=False) for letter in LETTERS]
            assert all(sequence[:-1] == ids for sequence in append_ids)
            candidates = [sequence[-1] for sequence in append_ids]
            assert len(set(candidates)) == len(LETTERS)
            samples.append({"source_index": index, "subject": subject, "target": item["answer"],
                            "prompt_tokens": ids, "option_tokens": candidates})
    return samples


def evaluate(model, samples, variant):
    rows = []
    for start in range(0, len(samples), BATCH_SIZE):
        batch = samples[start:start + BATCH_SIZE]
        length = max(len(item["prompt_tokens"]) for item in batch)
        ids = torch.full((len(batch), length), model.config.pad_token_id, dtype=torch.long)
        mask = torch.zeros_like(ids)
        for i, item in enumerate(batch):
            tokens = item["prompt_tokens"]
            ids[i, -len(tokens):] = torch.tensor(tokens, dtype=torch.long)
            mask[i, -len(tokens):] = 1
        positions = (mask.cumsum(-1) - 1).clamp_min(0)
        logits = model(input_ids=ids, attention_mask=mask, position_ids=positions,
                       use_cache=False, logits_to_keep=1).logits
        assert logits.shape == (len(batch), 1, model.config.vocab_size)
        assert logits.dtype == torch.float32 and torch.isfinite(logits).all()
        logprobs = logits[:, 0].to(torch.float64).log_softmax(-1)
        if start == 0:
            np.save(ARTIFACT / f"logits-{variant}.npy", logits[:, 0].numpy())
        for i, item in enumerate(batch):
            scores = logprobs[i, item["option_tokens"]]
            rows.append({"variant": variant, "source_index": item["source_index"], "subject": item["subject"],
                         "target": LETTERS[item["target"]], "prediction": LETTERS[int(scores.argmax())],
                         **{f"logp_{letter}": float(score) for letter, score in zip(LETTERS, scores)}})
    print(variant, len(rows), "matched multiple-choice items", flush=True)
    return rows


def summaries(rows):
    variants = ("framework", *task.VARIANTS)
    ref = {row["source_index"]: row["prediction"] for row in rows if row["variant"] == "fp32"}
    summary = []
    for variant in variants:
        for subject in (*SUBJECTS, "pooled"):
            subset = [r for r in rows if r["variant"] == variant and (subject == "pooled" or r["subject"] == subject)]
            correct = sum(r["target"] == r["prediction"] for r in subset)
            losses = []
            for row in subset:
                logp = [row[f"logp_{letter}"] for letter in LETTERS]
                peak = max(logp)
                losses.append(peak + math.log(math.fsum(math.exp(x - peak) for x in logp)) - row[f"logp_{row['target']}"])
            summary.append({"variant": variant, "subject": subject, "questions": len(subset), "correct": correct,
                            "accuracy": correct / len(subset), "choice_nll": math.fsum(losses) / len(subset),
                            "prediction_flips_vs_fp32": sum(r["prediction"] != ref[r["source_index"]] for r in subset)})
    return summary


@torch.inference_mode()
def main():
    assert json.loads((HERE / "verification.json").read_text())["status"] == "pass"
    ARTIFACT.mkdir(exist_ok=True, parents=True)
    task.LOCAL = ARTIFACT
    torch.set_num_threads(THREADS)
    torch.set_num_interop_threads(1)
    torch.set_default_dtype(torch.float32)
    torch.manual_seed(task.SEED)
    tokenizer = AutoTokenizer.from_pretrained(MODEL, local_files_only=True)
    samples = examples(tokenizer)
    task.write_json(HERE / "mmlu-inputs.json", {"data": str(SOURCE.relative_to(WORKSPACE)), "sha256": digest(SOURCE),
                                                 "seed": task.SEED, "samples": samples})
    model = AutoModelForCausalLM.from_pretrained(MODEL, local_files_only=True, dtype=torch.float32,
                                                 attn_implementation="sdpa").eval()
    modules = {MODULE: model.model.layers[0].get_submodule(MODULE)}
    scales = json.loads((HERE / "calibration.json").read_text())
    files = [Path(__file__), HERE / "mmlu-protocol.md", HERE / "mmlu-inputs.json", HERE / "calibration.json",
             HERE / "run-manifest.json", LIBRARY, MODEL / "model.safetensors", MODEL / "tokenizer.json", SOURCE]
    task.write_json(HERE / "mmlu-manifest.json", {
        "repository": "google/gemma-3-1b-it", "revision": REVISION, "scope": SCOPE, "subjects": SUBJECTS,
        "selection_per_subject": 12, "options": tuple(f" {letter}" for letter in LETTERS),
        "batch_size": BATCH_SIZE, "threads": THREADS, "command": [sys.executable, *sys.orig_argv[1:]],
        "sha256": {str(path.relative_to(WORKSPACE)): digest(path) for path in files},
    })
    rows = evaluate(model, samples, "framework")
    kernel = task.Kernel(LIBRARY, THREADS)
    for variant in task.VARIANTS:
        with task.replace_linears(kernel, modules, scales, variant, SCOPE) as counts:
            rows.extend(evaluate(model, samples, variant))
        assert counts[MODULE]["calls"] == len(samples) // BATCH_SIZE
    task.write_csv(HERE / "mmlu-results.csv", rows)
    task.write_csv(HERE / "mmlu-summary.csv", summaries(rows))


if __name__ == "__main__":
    main()
