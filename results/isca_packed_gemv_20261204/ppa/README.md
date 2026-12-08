# Matched packed GEMV arithmetic and exchange energy

The four-stage ordered Posit32 and IEEE binary32 MAC pipelines and the existing four-lane IEEE/Posit exchange were characterized as three physical blocks. The Posit MAC uses four frozen `Posit32MulAdd` instances. The IEEE MAC uses four `fpnew_fma` instances, with the same one-step-per-stage registers, row tags, and valid handling. The mapped exchange supports one group of four conversions in either direction. The control logic, weight unpack, row accumulators outside the pipeline, activation SRAM, FIFO, external memory, and cross-block interconnect lie outside the energy and area boundary.

The flow uses the corrected Slang frontend, Yosys/ABC, and OpenROAD with Nangate45 typical at 1.10 V and 25 °C. All blocks use a common 20 ns clock, zero external input and output delay, and no specified off-block load. The primary result uses legal placement, synthesized clock trees, global routing guides, estimated wire RC, and hold repair with a 0.10 ns placement target. Area is standard-cell area. The physical result is a single-corner estimate using routing guides and estimated parasitics.

| Block | Standard-cell area (µm²) | 20 ns setup slack (ns) | Hold slack (ns) | Max slew, cap, and fanout violations reported |
| --- | ---: | ---: | ---: | ---: |
| Posit32 ordered MAC | 70,836 | +7.550 | +0.092 | 0 |
| IEEE binary32 ordered MAC | 35,245 | +13.912 | +0.094 | 0 |
| IEEE/Posit exchange | 23,837 | +16.261 | +0.096 | 0 |

## Checked workload

The captured Qwen3-0.6B MLP `down_proj` slice has 32 output rows, 256 reduction terms, and token index 32. It uses streaming, regular four-cycle service per 128-bit beat, and a 12-cycle read response. The driver records one pin sample per RTL clock from the accepted command to the final acknowledged store. Samples preserve the operands presented during idle and invalid cycles. The Posit arms convert 64 activation groups and eight output groups. Those reads and writes are common to all arms.

Every gate trace checks all 2,048 returned four-step partial sums and their row tags bit for bit. The independent references use SoftPosit `p32_mulAdd`, host `fmaf` in round-to-nearest-even mode, and independent binary32/Posit conversion routines. Each Posit trace checks 288 conversion words. The gate checks found zero mismatches at the mapped, globally routed, and hold-repaired stages. MAC and exchange latency were four and six clock edges respectively. The measured zero-delay activity covers every connected signal pin, including the clock tree. The hold-repaired reports annotate 210,501 Posit MAC pins, 98,062 IEEE MAC pins, and 60,554 exchange pins. OpenSTA lists only the 31, 35 and 78 disconnected dummy clock-load outputs, respectively, as unannotated.

The power model integrates combinational and sequential internal, net switching, and leakage power over the full captured run. Clocks continue to run between issued groups. The digital simulation samples after settling on each half-cycle and therefore excludes delay-dependent glitches. The signed probes independently check both arithmetic formats and both directions of conversion. The static idle control drives all block inputs low apart from clock and reset.

| Arm | Cycles | Weight reads (128-bit beats) | MAC (nJ) | Exchange (nJ) | Dynamic total (nJ) | Total (nJ) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Posit16 packed | 4,509 | 1,024 | 278.371 | 108.003 | 181.234 | 386.374 |
| Posit16 expanded to Posit32 | 8,605 | 2,048 | 452.964 | 204.356 | 265.957 | 657.320 |
| FP16 packed | 4,457 | 1,024 | 167.140 | | 92.521 | 167.140 |
| BF16 packed | 4,457 | 1,024 | 167.058 | | 92.437 | 167.058 |
| FP32 | 8,553 | 2,048 | 267.629 | | 124.642 | 267.629 |

Under an additive energy model with equal per-beat read cost for the two arms, Posit16 saves 1,024 weight reads relative to FP32. The MAC and exchange consume an additional 118.745 nJ, giving a crossover at **115.96 pJ per avoided 128-bit weight read**. A dynamic-only calculation gives **55.27 pJ per avoided read**. Both assume equal energy for the common external activation reads and output writes, and zero cost difference for all other terms outside the measured boundary. The byte-matched FP16 and BF16 arms save the same weight traffic with 219.23 nJ and 219.32 nJ less modeled block energy than Posit16, respectively. These values apply to the specified trace and clock.

## Reproduction

Use the parent RTL harness to capture the `p16`, `p16-expanded`, `fp16`, `bf16`, and `fp32` runs into `../local/activity/` from the Qwen3 32 × 256 fixture. The fixture location and observed command parameters are recorded in the parent experiment. Run the following commands in this directory.

```bash
set -euo pipefail
fixture=../local/fixtures/qwen3-0.6b-mlp-down_proj-32x256-t32
if [[ ! -f "$fixture/p16.bin" ]]; then
  python3 ../fixtures.py --model qwen3-0.6b --rows 32 --depth 256 --token 32
fi
python3 ../build.py --tag trace
mkdir -p ../local/activity
for arm in p16 p16-expanded fp16 bf16 fp32; do
  ../local/trace/Vcompare_top "$fixture/$arm.bin" 4 12 1 "../local/activity/$arm"
done
python3 activity.py --build
for variant in posit ieee exchange; do
  python3 map.py "$variant"
  python3 place.py "$variant"
  python3 place.py "$variant" --hold-repair
done
for stage in mapped grt grt-hold; do
  for item in posit:p16-mac posit:p16-expanded-mac ieee:fp16-mac ieee:bf16-mac ieee:fp32-mac exchange:p16-exchange exchange:p16-expanded-exchange; do
    variant=${item%:*}
    trace=${item#*:}
    python3 activity.py --stage "$stage" "$variant" "qwen-$trace" \
      --capture "../local/activity/$trace.txt"
  done
done
for variant in posit ieee exchange; do
  for stage in mapped grt-hold; do
    python3 activity.py --stage "$stage" "$variant" signed
    python3 activity.py --stage "$stage" "$variant" idle
  done
done
python3 summarize.py
python3 verify.py
```

The per-trace JSON files capture power, gate-check counts, annotation diagnostics, and SHA-256 hashes. `summary.json` contains the modeled energy and area for the three stages and the conditional crossovers. The larger intermediates and timing reports are under `local/`.
