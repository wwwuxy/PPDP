# Ideal exact-accumulation reference: measured local error

The comparison reused all 4,608 existing layer-0 test coordinates and exactly the same P32 input encodings as the six-format accuracy experiment. T denotes the original binary32 integer-exact dot, Q the exact dot of encoded P32 inputs, O the existing ordered P32 fused-MAC output, and I the result of rounding Q once to P32 with the standard virtual-U1 ties-to-even rule. This is an **ideal exact-accumulation software reference**.

| Model | N | Ordered total NRMSE (O−T) | Ideal total NRMSE (I−T) | Ordered / ideal |
|---|---:|---:|---:|---:|
| Qwen3-0.6B | 1,792 | 4.2959e-8 | 1.5850e-9 | 27.10 |
| Gemma3-1B | 1,792 | 4.7266e-8 | 2.6975e-9 | 17.52 |
| Phi-4-mini | 1,024 | 3.8751e-8 | 1.4514e-9 | 26.70 |
| All models | 4,608 | 4.7146e-8 | 2.6815e-9 | 17.58 |

All error types below use the same denominator, sqrt(sum(T²)). The decomposition separates input encoding from accumulation/final rounding. NRMSE terms need not add because signed errors can cancel.

| All-model error | NRMSE relative to T energy | Maximum absolute error |
|---|---:|---:|
| Encoded-input exact dot Q−T | 1.3709e-16 | 8.1051e-15 |
| Ordered accumulation/final rounding O−Q | 4.7146e-8 | 4.1246e-6 |
| Ideal final rounding I−Q | 2.6815e-9 | 2.3557e-7 |
| Ordered total O−T | 4.7146e-8 | 4.1246e-6 |
| Ideal total I−T | 2.6815e-9 | 2.3557e-7 |
| Ideal minus ordered I−O | 4.7115e-8 | 4.2915e-6 |

The ideal output encoding differed from the ordered output on 4,397 coordinates and matched on 211. Absolute total error relative to T decreased on those 4,397 coordinates, with no increases in this sample. The observed input-encoding error is much smaller than the accumulation error on these inputs; this does not establish the same relation for other distributions. The all-model pooling is strongly influenced by Gemma projection energy, so model and per-projection tables should accompany the pooled value.

Executed validation passed: every one of 21,168,128 encoded operand occurrences matched the independent integer encoder; all 4,608 recomputed ordered outputs matched the frozen accuracy output bits; all original T integers were recomputed exactly; all final ideal outputs matched the standard-based integer rounding helper. There were 52 hand literal/sign-cancellation/clamp/RNE-boundary checks and 54 independent Fraction dot checks. A separate audit checked all 4,608 final roundings using Fraction and virtual-U1 thresholds, all saved exact error decompositions, 108 projection rows, 24 pooled rows and 68 hashes. Both `verification.json` and `independent-verification.json` report PASS. The source accuracy CSVs, encoder, and private corrected SoftPosit archive retained their hashes.

For software range auditing, every product and feature-order prefix sum was tracked as an exact signed integer in units of 2^-240. The largest observed prefix magnitude and final-sum magnitude each required 246 magnitude bits; the largest product required 245 magnitude bits; maximum K was 8,192. Complete exact sums and per-dot maximum prefix/product integers are retained. These are measured arithmetic ranges for the software experiment. They are not a specification or demonstration of hardware quire capacity, storage width, carry logic, timing or implementation cost.

This evidence quantifies the numerical error associated with per-step P32 rounding for the fixed local linear dots. It does not implement a quire or measure a hardware area/clock/energy tradeoff, and it does not imply model task-accuracy gains. It retains the original one-prompt, one-layer, correlated-sampling, reduced-precision-checkpoint and native-P32-output limitations. No new native FP32 datapath or other RTL was added.

Reproduction is in `protocol.md`. After the main run, independently audit saved outputs with:

```bash
OMP_NUM_THREADS=8 MKL_NUM_THREADS=8 OPENBLAS_NUM_THREADS=8 PYTHONPATH=results/review_supplement_20261202/local/python-packages python3 results/review_supplement_20261202/quire_reference/verify_reference.py > results/review_supplement_20261202/quire_reference/verification.log 2>&1
```
