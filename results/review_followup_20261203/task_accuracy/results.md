# Qwen3-0.6B next-token sensitivity

The same 1,520 next-token labels came from eight WikiText-2 windows and eight
Tiny Shakespeare windows. Each condition retained a complete model forward.
The intervention replaced either the full layer-zero MLP down projection or all
seven layer-zero linear projections. The matched FP32 condition used the same
replacement boundary and feature order with ordered FP32 FMA. All projections
returned binary32 values to the framework. The protocol specifies calibration
regions, rounding, scales and accumulation for each format. [Protocol](protocol.md)

| Format | Down projection PPL | Layer-zero linear PPL | Layer-zero top-1 correct | Layer-zero predictions changed vs. FP32 |
|---|---:|---:|---:|---:|
| FP32 | 96.99479 | 96.99479 | 408 | 0 |
| BF16 | 96.99949 | 96.99854 | 408 | 2 |
| FP16 | 96.99409 | 96.99660 | 408 | 0 |
| FP8 E5M2 | 97.05042 | 96.89005 | 401 | 98 |
| INT8 | 96.59591 | 96.66462 | 405 | 106 |
| Posit32/es2 | 96.99473 | 96.99474 | 408 | 0 |

Posit32 agreed with the matched FP32 top-1 prediction on every scored token in
both scopes. Mean NLL moved by −5.82e-7 and −5.28e-7 respectively. The local dot
error advantage reported for the original traces therefore corresponds to almost
no change in this sample's task metric. PPL and top-1 can move differently.
Layer-zero INT8 lowered pooled PPL while top-1 dropped from 408 to 405 correct.
Report these as descriptive results for the fixed texts, checkpoint and
calibration. The rest of the model used the same FP32 framework execution.

The verifier independently reconstructed per-window and pooled aggregates from
18,240 scored intervention rows and 1,520 framework-control rows. It checked 432
selected projection outputs and 24 full-length Posit32 dots with an integer
oracle, along with logits, calibration boundaries and provenance hashes.
[Validation](verification.json) · [Per-corpus layer-zero results](layer0_linear-summary.csv)
· [Per-corpus down-projection results](down_proj-summary.csv)

This experiment measures numerical sensitivity at two intervention scopes.
Hardware area, execution time and energy require a common implementation
boundary and separate measurements.
