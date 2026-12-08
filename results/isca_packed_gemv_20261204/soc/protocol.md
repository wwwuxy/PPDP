# Packed GEMV on CVA6/Ara

The RV64 firmware submits one cold GEMV through MMIO in the frozen four-lane CVA6/Ara simulator. Both arithmetic endpoints use the same 128-bit port and 1 MiB SRAM window at `0x80000000`. The existing AXI-to-memory path has priority. Each engine request receives a grant on an eligible cycle when the CPU port is free. The second build makes every fourth cycle eligible for accelerator grants while retaining the CPU priority and the one-cycle response to a granted read.

The firmware reads `cycle` after `fence iorw, iorw` before writing the descriptor and again after polling for completion. Bit-accurate output validation operates on cold FP32 output storage after the second read. Engine cycles start when the packed endpoint accepts the command and end with the final SRAM store grant. The arithmetic endpoints are four ordered Posit32 fused steps with FP32 exchange, and four ordered FPnew FP32 fused steps. Posit16 uses `es=2`. The FP16 and BF16 paths widen their weights to FP32 before accumulation. [Firmware](firmware.c) · [MMIO adapter](soc_engine.sv)

The command register at `0xd0000040` holds rows in bits 15:0, format in bits 17:16, the Posit selector in bit 18, eager streaming in bit 19 and reduction length in bits 47:32. The three preceding registers hold the aligned matrix, activation and output addresses. Status follows the command register. Read-only counters follow status and report granted vector, weight and output beats, engine cycles, and accepted MAC and exchange operations. Each beat covers 16 bytes. The old shell signature is checked with the same packed firmware as a negative control. [Negative control](frozen-interface-check.json)

Each trace uses token 32 from the cached `mlp.down_proj` and the first 32 output rows. The Qwen3 cohorts cover the first 256 reduction terms and all 3,072 terms. The Gemma3 cohort covers all 6,912 terms. The run loop requires the expected count and checksum, exact equality of every output word against the ordered reference for the selected arithmetic, and a successful CPU exit. The expanded arms use the same quantized values as their packed counterpart. The canonical FP32 arm uses the captured FP32 weights. [Small trace](small-results.json) · [Full-reduction traces](full-reduction-results.json)

Run from this directory after generating the three fixtures in the parent experiment.

```bash
python3 build.py --jobs 7
python3 measure.py qwen3-0.6b-mlp-down_proj-32x256-t32 --arm p16 --red --jobs 1 --name frozen-interface-check
python3 measure.py qwen3-0.6b-mlp-down_proj-32x256-t32 --mode both --jobs 3 --name small-results
python3 measure.py qwen3-0.6b-mlp-down_proj-32x3072-t32 gemma3-1b-mlp-down_proj-32x6912-t32 --jobs 4 --name full-reduction-results
python3 build.py --jobs 7 --grant-interval 4
python3 measure.py qwen3-0.6b-mlp-down_proj-32x3072-t32 --arm p16 --arm p16-expanded --arm fp16 --arm fp16-expanded --arm bf16 --arm bf16-expanded --grant-interval 4 --jobs 4 --name grant4-results
```

The build manifests retain the exact inputs and simulator hashes. The one-cycle build predates six observation-only output ports added to the parent comparison wrapper. Removing those ports and their continuous assignments reproduces the earlier wrapper’s source checksum. Both builds use the same packed scheduler and arithmetic source hashes. [One-cycle build](build.json) · [Four-cycle build](build-grant4.json)
