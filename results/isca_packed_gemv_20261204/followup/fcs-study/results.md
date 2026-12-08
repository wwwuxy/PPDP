# FCS matched-quality projection experiment

The two-model study aligns all five formats against ordered FP32. It combines paired task comparisons, bit-checked first-layer linear replays, and scoped physical estimates.

## Task quality

GPT-2 starts with an FP32 checkpoint and Qwen3-0.6B with a BF16 checkpoint. The study replaces every first-layer linear projection and uses the same host execution for the other operations. The models use 16 and 8 disjoint 128-token WikiText-2 windows. The resulting 3,048 next-token predictions are paired across formats. The prespecified tolerances against ordered FP32 are at most +0.5% perplexity and at most a 1-percentage-point loss in next-token accuracy. Both are tested using one-sided 97.5% per-comparison bounds on 100,000 paired window bootstrap draws.

All four packed formats meet both margins for both models. Posit16 and FP16 agree with every sampled FP32 top-1 choice. BF16 changes 3 choices in GPT-2 and zero in Qwen3. INT8 changes 20 and 11 choices. The INT8 upper perplexity limits are +0.251% and +0.345%, and the lower accuracy limits are −0.148 and −0.098 percentage points. The top-1 disagreements quantify fidelity to the FP32 choice, while the accuracy cutoff uses agreement with the true target. [Quality results](quality-matched.json) · [GPT-2 token archive](../../task-gpt2-fcs-match/manifest.json) · [Qwen3 token archive](../../task-qwen3-fcs-match/manifest.json)

## Hardware cost

The RTL replays cover all 4 and 7 linear projections of a single cached decode step on GPT-2 and Qwen3. Each starts from a 32-token prompt with FP32 KV state. The simulations use batch one, a grant every four cycles, and a 12-cycle read return. There are 44 new projection checks across two simulator builds per added format. All 76,800 result words match bit for bit. The three 16-bit formats transfer the same weight bytes. The INT8 endpoint uses tile-local streaming with scale metadata, and the other endpoints share cross-tile scheduling.

| Model | Weight format | Weight MiB | Projection cycles | Estimated SRAM clock µJ | Conditional engine mJ |
|---|---|---:|---:|---:|---:|
| GPT-2 | FP32 | 27.000 | 7,090,276 | 85.88 | 1.573 |
| GPT-2 | Posit16 | 13.500 | 3,551,396 | 43.02 | 0.977 |
| GPT-2 | FP16 | 13.500 | 3,551,332 | 43.02 | 0.802 |
| GPT-2 | BF16 | 13.500 | 3,551,332 | 43.02 | 0.801 |
| GPT-2 | INT8 | 6.763 | 1,802,532 | 21.62 | 0.414 |
| Qwen3 | FP32 | 60.000 | 15,751,343 | 190.79 | 3.434 |
| Qwen3 | Posit16 | 30.000 | 7,887,135 | 95.53 | 2.150 |
| Qwen3 | FP16 | 30.000 | 7,887,023 | 95.53 | 1.764 |
| Qwen3 | BF16 | 30.000 | 7,887,023 | 95.53 | 1.775 |
| Qwen3 | INT8 | 15.023 | 3,991,615 | 47.98 | 0.915 |

Accepted weight traffic includes the metadata beat per INT8 tile. INT8 saves projection cycles by factors of 1.97 on GPT-2 and 1.98 on Qwen3 relative to Posit16 in the measured service setting. This makes it the lowest-traffic format admitted by the measured task-quality margins. The earlier GPT-2 weight-only experiment shows a separate benefit for Posit16 at equal storage width, with 72.3% lower output KL divergence than FP16 against FP32. That control keeps the arithmetic fixed to FP32.

The SRAM component is the calibrated 128-bit access clock cost times the accepted read and write counts. The engine scenario multiplies the model-specific short-block energy per cycle by the recorded layer cycles. Short calibration covers all ten model and format combinations, with 20 ns Nangate45, placement-estimated RC and zero-delay activity. The Qwen3 calibration uses a separate archived short-block prompt. Host operations, memory peripherals, and integrated system timing are outside these hardware boundaries. [GPT-2 RTL](layer-gpt2/results.json) · [Qwen3 RTL](layer-qwen3/results.json) · [Short calibration](power/calibration-summary.json) · [Layer energy](power/layer-energy.json) · [Verification](layer-verification.log)

## Reproduction and inputs

The run conditions and margin choices appear in the [experiment protocol](../../../../../paper-latex/fcs/plan/experiment-protocol.md). Use a new tag when rerunning the quality forward passes so the archived token scores stay available. From the workspace root, the quality analyzer verifies the checkpoint and reference-library identity against the prior holdout and reconstructs the paired bounds from token records.

    python3 PPDP/results/isca_packed_gemv_20261204/followup/fcs-study/quality_analysis.py

The RTL and physical folders retain per-projection logs, exact fixtures, build and output digests, and calibrated energy artifacts.
