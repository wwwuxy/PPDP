# Bandwidth crossover and figure cross-check

The extension uses existing 32-row Qwen3 and Gemma 3 down-projection fixtures at their full reduction lengths of 3,072 and 6,912. It tests shared-weight batches of 1, 2, and 4 for Posit16 and FP32. Four added grant intervals (3, 5, 6, and 7 cycles per 128-bit beat) fill the gaps in the original 1, 2, 4, and 8 sweep. The read return remains at 12 cycles. The fixture hashes match the original experiment. The runner checks the simulator against its build manifest and compares each output with the ordered reference in the frozen fixture.

All 48 runs passed, covering 3,584 output words. The table reports FP32 cycles divided by Posit16 cycles.

| Model | Batch | \(g=3\) | \(g=4\) | \(g=5\) | \(g=6\) | \(g=7\) |
|---|---:|---:|---:|---:|---:|---:|
| Qwen3-0.6B | 1 | 1.9390 | 1.9396 | 1.9397 | 1.9398 | 1.9400 |
| Qwen3-0.6B | 2 | 1.4535 | 1.8846 | 1.8868 | 1.8869 | 1.8870 |
| Qwen3-0.6B | 4 | 0.9982 | 0.9988 | 1.2140 | 1.4179 | 1.6109 |
| Gemma 3 1B | 1 | 1.9402 | 1.9405 | 1.9405 | 1.9406 | 1.9407 |
| Gemma 3 1B | 2 | 1.4555 | 1.8870 | 1.8879 | 1.8880 | 1.8880 |
| Gemma 3 1B | 4 | 0.9992 | 0.9995 | 1.2152 | 1.4196 | 1.6134 |

The weight-issue bound changes at \(g=B\) for FP32 and \(g=2B\) for Posit16. The measured transition is visible at \(B=2,g=3\) and \(B=4,g=5\), with cycle ratios slightly below the ideal \(1.5\times\) and \(1.25\times\) respectively. RTL cycles include activation loads and output writes. Weight payloads are fixed within each shape and format across batches.

| Additional analysis of existing measurements | Cross-check |
|---|---|
| Cross-tile prefetch | The five grant intervals \(g=1,2,4,8,16\) remove 39, 42, 84, 72, and 48 cycles, respectively, at each of the four 32-row reduction lengths. At \(g=4\), the share falls from 23.3% for \(K=12\) to 0.16% for \(K=3072\). See [tile-local](../../cross_tile_control/cycles.csv) and [cross-tile](../../cross_tile_sweep/cycles.csv). |
| Shared SRAM | The 16 arms include Ara FP32 and three matched GEMV arms. At \(K=3072,g=4\), Ara and matched IEEE FP32 take 112,528 and 101,528 fenced cycles. The FP16 and Posit16 arms take 52,380 and 52,402 cycles and each removes 12,288 accepted reads from the matched FP32 arm. See [shared-port counters](../../soc/shared-traffic.json). |
| Physical cost | Engine energy divides picojoules by \(10^6\) for \(\mu\mathrm{J}\) per full batch. The area series uses the two engine netlists after global routing. See [reference measurements](../results.md). |

Run from the workspace root.

    python3 PPDP/results/isca_packed_gemv_20261204/followup/evaluation-refinement/run.py
    python3 PPDP/results/isca_packed_gemv_20261204/followup/verify_followup.py

[New RTL records with simulator, fixture and log hashes](batch-grants.json) · [Original batch sweep](../batch-sweep.json) · [Verified aggregation](../verification.json)
