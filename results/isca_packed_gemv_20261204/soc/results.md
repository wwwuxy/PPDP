# Packed GEMV through CVA6 firmware

Each case produced exact FP32 output words under its own ordered arithmetic reference and the expected SRAM traffic and operation counts. The earlier SoC rejected the packed command interface, and the integrated simulator completed all 28 cases at the original SRAM grant rate. [Protocol](protocol.md) · [Interface check](frozen-interface-check.json)

| Trace shape | Schedule | Posit16 / expanded Posit32 cycles | FP16 or BF16, packed / expanded cycles | Packed / expanded weight bytes |
|---|---|---:|---:|---:|
| Qwen3 32 × 256 | Streaming | 2,323 / 2,323 | 2,257 / 2,257 | 16,384 / 32,768 |
| Qwen3 32 × 256 | Fill then drain | 3,423 / 4,545 | 3,357 / 4,489 | 16,384 / 32,768 |
| Qwen3 32 × 3,072 | Streaming | 25,555 / 25,555 | 25,489 / 25,489 | 196,608 / 393,216 |
| Gemma3 32 × 6,912 | Streaming | 57,235 / 57,235 | 57,169 / 57,169 | 442,368 / 884,736 |

The table reports fenced CVA6 cycles through MMIO submission and final memory-resident output. Packed and expanded runs used identical arithmetic within each weight format. For each packed or expanded pair, the activation and output traffic stayed fixed. Unthrottled streaming halved weight traffic at the same cycle count. The small fill-then-drain run also reduced cycles. The 32-row cohorts with full reduction cover subsets of the original projection outputs. [Small runs](small-results.json) · [Full-reduction runs](full-reduction-results.json)

With accelerator grants eligible once every four cycles, all six streaming arms on the full-reduction Qwen3 trace passed the same exact checks. The maximum eligible rate was 0.25 beats per cycle. Posit16 took 52,439 fenced cycles and its value-identical expanded arm took 101,587, a 1.94× reduction in elapsed cycles. The corresponding FP16 and BF16 arms took 52,373 cycles packed and 101,543 cycles expanded. All three packed arms read 196,608 weight bytes versus 393,216 bytes in the expanded arms. [Four-cycle runs](grant4-results.json)
