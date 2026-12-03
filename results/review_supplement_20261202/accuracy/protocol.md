# Local linear-dot precision protocol

Protocol fixed before executing the comparison on 2026-12-03. This is a software numerical experiment, not a DFPVU hardware implementation or a model task-accuracy evaluation.

## Scope, inputs, and split

Use official local Qwen3-0.6B, gemma-3-1b-it, and Phi-4-mini-instruct checkpoints. Export all traceable rank-2 linear projections in decoder layer 0 using `tools/export_llm_p32_trace.py --tokens 128 --layer 0 --compute-dtype float32 --capture-add`, in offline mode with at most eight OpenMP/BLAS threads. The prompt is the exporter's fixed `The quick brown fox jumps over the lazy dog.`; its token sequence repeats until 128 tokens. The exact token IDs, tensor shapes, actual input/weight/output dtypes, and SHA-256 hashes are retained in `input-manifest.json`. Raw exported tensors and sampled raw bit arrays remain in ignored `local/` storage. These weights originally come from reduced precision pretrained checkpoints: loading as float32 does not recover discarded checkpoint precision.

All six schemes consume the same captured binary32 activation and weight words, and compute the bias-free dot for identical `(token, output channel)` coordinates. The captured framework output is hashed for provenance but is never the golden reference. Existing `*-auto` BF16-forward traces are not used. The float32 forward determines shared activations; low precision results are not fed into subsequent layers.

Tokens 0–31 form activation calibration data and tokens 32–127 form the test coordinate pool. This is a deterministic within-sequence split, not independent text or dataset splits. For each model and projection, sample 256 distinct coordinates uniformly without replacement from 96 test tokens × all output channels. Python `random.Random` seed is `0x20261202 XOR little_endian(first_8_bytes(SHA256(profile + ':' + module)))`. Record the exact coordinates and seeds in `coordinates.csv`. No statistical independence or population coverage is inferred from these correlated samples.

## Numerical semantics

Every dot visits feature indices `0,1,...,K-1`, starting from exact zero. The following choices are fixed before measurement:

| Scheme | Input representation | Dot and output semantics |
|---|---|---|
| P32(es2) ordered fused MAC | Round binary32 words to 32-bit posit with es=2. Posit Standard 2022 §4.1 virtual 33-bit threshold and ties-to-even; nonzero underflow clamps to minpos and overflow to maxpos. | Locally corrected SoftPosit `p32_mulAdd(a,b,c)` once per feature; each fused operation rounds to P32. Final P32 decoded exactly to binary64 solely for analysis. No quire and no extra binary32 output rounding. |
| FP32 FMA | Original binary32 words | Ordered C++ `std::fma(float,float,float)`, one binary32 rounding per operation, RNE, gradual underflow. |
| BF16 + FP32 FMA | RNE both operands to E8M7, then exact binary32 widening | Same ordered binary32 FMA accumulator and binary32 final result. |
| FP16 + FP32 FMA | RNE both operands to E5M10, gradual underflow, nonsaturating overflow to infinity; exact binary32 widening | Same ordered binary32 FMA accumulator and binary32 final result. |
| FP8(E5M2) + FP32 FMA | Unscaled E5M2 (bias 15, min subnormal 2^-16, max finite 57344), RNE, gradual underflow, nonsaturating overflow to infinity; exact binary32 widening | Same ordered binary32 FMA accumulator and binary32 final result. Scale is exactly 1; no FP8 calibration or adaptive scaling. |
| INT8 + INT32 | Symmetric signed range [-127,127], zero point 0; round quotient to nearest even then clip | Exact integer dot, with a checked K·127² ≤ INT32_MAX bound, followed by `float32((float64(accumulator) * activation_scale) * weight_scale)`. |

For INT8, set one activation scale per projection to `max(abs(calibration activation))/127`; set a weight scale for each output channel to `max(abs(whole channel weight))/127`. A zero maximum gives scale 1. Scale computation and division are binary64, rounding is NumPy `rint` (ties to even), and scales are frozen before test evaluation. Retain all channel scales in the input manifest and the selected activation/channel scales and exact accumulator in every INT8 raw result row. This is a specified simple static calibration baseline; it is not a claim about optimized commercial INT8 or FP8 kernels. INT8 clipping and zero counts are reported. No calibration is needed by the floating schemes.

FP32 arithmetic runs with FE_TONEAREST and gradual underflow (ARM FPCR FZ/FZ16 disabled on the present machine; x86 fallback disables FTZ/DAZ), compiled with `-fno-fast-math -frounding-math -ffp-contract=off`. Explicit `std::fma` remains fused. Conversion code uses raw binary32 integer words; all posit decoding/comparison operands have at most 29 significand bits and exactly fit binary64. Target posit rounding thresholds therefore compare exact dyadic numbers. SoftPosit is separately built with C++ (required by this snapshot's header initializers) under `accuracy/local/build`, from `../local/SoftPosit-rne-corrected` at upstream revision `17d5628185b31828b10c1f910c9bf65737e83640` plus the documented correction in `../reference/softposit-rne-correction.patch`; neither the shared source nor the primary experiment library is mutated. This is a locally corrected reference, not pristine upstream SoftPosit.

## Independent golden and metrics

Decode each finite binary32 word into an exact signed Python integer in units of 2^-149: for normal exponent field e and 23-bit fraction f, units are `sign·(2^23+f)·2^(e-1)`; for subnormal/zero, units are `sign·f`. Sum integer products to obtain the mathematically exact dot in units of 2^-298. Store the full integer in raw CSV. This golden uses no SoftPosit, floating point matmul, captured forward output, or BF16 forward reference. It includes no bias.

For each finite result, construct its exact integer on the same 2^-298 grid from `as_integer_ratio()`, subtract the exact golden integer, then convert that exact difference to binary64 for statistics. Per-projection N is 256 per scheme. NRMSE is `sqrt(sum(error²)/sum(exact_dot²))`; max absolute error and mean absolute error use the same sampled coordinates. Pool sums of squared errors and squared references across projections (and optionally models) before taking the square root; do not average NRMSEs. Raw predictions and errors are in `dot-results.csv`, projection metrics in `per-projection.{csv,json}`, and model/all-model pooled metrics in `pooled.{csv,json}`. Pooled metrics are sensitive to projection output magnitude; projection tables are the primary detailed evidence. Zero-reference, zero-output, operand-to-zero, nonfinite operand/output, and clipped-operand counts accompany the metrics. Operand counts are sampled occurrences (each coordinate contributes 2K), not distinct tensor entries. Intermediate exceptional events and internal saturation are not instrumented; finite-input/output counts alone do not prove their absence.

## Validation and allowed claims

Before the comparison, validate each software BF16/FP16/E5M2 converter against CPU PyTorch using 200,000 seeded random raw binary32 words (excluding nonfinites), every finite target encoding, all adjacent finite nonnegative-target midpoints and their ±binary32-neighbor values, both signs, and selected overflow anchors. Preserve signed zero. Validate a binary32 FMA anchor that separates fused from separately rounded multiply/add, exact integer golden anchors, and posit input anchors. Build manifests hash source files and private binaries; runtime logs and software versions are retained. The parent supplement already records two independent integer-oracle corrected-SoftPosit checks of 264,007 cases each, with zero mismatches; this experiment references that evidence and additionally checks local arithmetic on sampled inputs.

Allowed claim: differences in sampled, bias-free layer-0 linear outputs under these exact operand, calibration, accumulation, and sampling choices. Unsupported claims: perplexity, benchmark accuracy, end-to-end inference quality, training behavior, hardware speed/area/energy, broad format superiority, or a native FP32 hardware datapath. There is no efficiency claim or hardware ablation in this software experiment. Robustness/generalization is limited to the three models and all their layer-0 projections; other layers, prompts, orders of accumulation, tuned scaling, dynamic quantization, and independent task datasets remain untested. No new figure is needed.

## Primary numerical references

- [Posit Standard 2022, §4.1](https://posithub.org/docs/posit_standard-2.pdf): posit rounding rule; local reference validation and source patch are in the parent `reference/` directory.
- [ONNX float8 technical specification](https://onnx.ai/onnx/technical/float8.html): E5M2 layout, subnormals, RNE and nonsaturating conversion choice.
- [NVIDIA BF16 conversion documentation](https://docs.nvidia.com/cuda/cuda-math-api/cuda_math_api/group__CUDA__MATH____BFLOAT16__MISC.html) and [FP16 conversion documentation](https://docs.nvidia.com/cuda/cuda-math-api/cuda_math_api/group__CUDA__MATH____HALF__MISC.html): RNE conversion semantics used by the software baseline; no CUDA hardware is used.
- [ONNX QuantizeLinear](https://onnx.ai/onnx/operators/onnx__QuantizeLinear.html): linear scale, zero point, round-to-nearest-even and clipping framework. This experiment explicitly restricts the symmetric integer range to [-127,127] and computes scales in binary64.
- [GNU C Library FMA semantics](https://sourceware.org/glibc/manual/2.32/html_node/Misc-FP-Arithmetic.html): explicit fused multiply/add rounds once. [Arm FPCR register](https://support.arm.com/documentation/ddi0601/2023-12/AArch64-Registers/FPCR--Floating-point-Control-Register): rounding and flush controls. Runtime FMA and positive/negative subnormal anchors additionally check the effective environment.

## Reproduction

From the repository root, with the three completed float32 traces present:

```bash
OMP_NUM_THREADS=8 MKL_NUM_THREADS=8 OPENBLAS_NUM_THREADS=8 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 PYTHONPATH=results/review_supplement_20261202/local/python-packages python3 results/review_supplement_20261202/accuracy/run_accuracy.py > results/review_supplement_20261202/accuracy/logs/accuracy-run.log 2>&1
```

Use `--check-only` for converter/arithmetic checks. The script privately rebuilds its library and replaces only accuracy outputs. The exact initial export commands are recorded by model in `logs/export-commands.txt`.

Run the independent audit with the same environment prefix and `python3 results/review_supplement_20261202/accuracy/verify_accuracy.py`; its JSON summary is `verification.json`. It checks all CSV output encodings and exact errors, all sampled dots with an independent exact-product binary64 `math.fsum` implementation (one final binary64 rounding), 54 dots with 500-digit Decimal arithmetic and exact golden integer equality, all INT8 accumulators, all table aggregations, 20,008 posit input-conversion words against independent integer decoding/thresholds, and source/input/binary hashes.

For the fresh private-library SoftPosit oracle check, run from the repository root:

```bash
g++ -std=c++17 -O2 -I/home/wuxinyu/research/software/mamba/envs/ordeps/include -Iresults/review_supplement_20261202/local/SoftPosit-rne-corrected/source/include tools/validate_p32_fma_reference.cpp results/review_supplement_20261202/accuracy/local/build/libsoftposit-accuracy.a -o results/review_supplement_20261202/accuracy/local/build/validate-p32-fma
results/review_supplement_20261202/accuracy/local/build/validate-p32-fma --samples 100000 --seed 0x20261202
```

The Boost include path is machine-specific. This check is software-only. No Scala/Chisel test or non-Verilator hardware functional simulation is used.
