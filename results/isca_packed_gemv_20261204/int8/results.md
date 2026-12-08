# Packed INT8 weight results

All 60 Verilator cases matched every ordered FP32 output word. The accepted beat counts include one 16-byte scale beat per eight rows. Independent decoding of the saved packed payloads recovered the expanded FP32 weight bytes exactly. [Protocol](protocol.md) · [Build manifest](build.json)

## Streaming tiles

Both cycle columns use a 128-bit grant every four cycles. Packed weight traffic includes 64 bytes of metadata per trace.

| Trace | Packed / expanded weight bytes | Packed / expanded cycles, 1-cycle read latency | Packed / expanded cycles, 12-cycle read latency | Output NRMSE vs. FP64 |
|---|---:|---:|---:|---:|
| Qwen3 32 × 3,072 | 98,368 / 393,216 | 27,725 / 101,421 | 27,785 / 101,481 | 1.2883% |
| GPT-2 32 × 3,072 | 98,368 / 393,216 | 27,725 / 101,421 | 27,785 / 101,481 | 1.8955% |
| Gemma3 32 × 6,912 | 221,248 / 884,736 | 62,285 / 228,141 | 62,345 / 228,201 | 1.7472% |

The measured one-beat-per-cycle streaming cases took four additional cycles for INT8 relative to its expanded control, matching the four scale beats in each 32-row trace. The CSV files also retain the one-cycle-latency fill-then-drain runs and the signed-exponent fixture. [1-cycle read latency](tiles.csv) · [12-cycle read latency](tilesL12.csv)

## Full projections

The traces use all output rows and reduction terms at token 32. The table shows streaming with one eligible beat every four cycles and one-cycle read latency.

| Trace | Packed weight bytes incl. metadata | Expanded weight bytes | Packed / expanded cycles | Output NRMSE vs. FP64 |
|---|---:|---:|---:|---:|
| Qwen3 1,024 × 3,072 | 3,147,776 | 12,582,912 | 792,061 / 3,150,333 | 1.1851% |
| GPT-2 768 × 3,072 | 2,360,832 | 9,437,184 | 594,813 / 2,363,517 | 3.0021% |
| Gemma3 1,152 × 6,912 | 7,964,928 | 31,850,496 | 2,000,445 / 7,971,261 | 1.3365% |

The full-projection table measures engine cycles in a regular simulated memory service schedule. At one eligible beat per cycle the packed results used 128, 96, and 144 extra cycles compared with the corresponding expanded results, equal to the number of scale beats. [Full projection runs](full.csv)
