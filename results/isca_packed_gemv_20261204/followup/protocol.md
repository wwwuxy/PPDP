# Packed GEMV follow-up protocol

Use captured down-projection tensors and the existing ordered arithmetic references. Keep the previous run logs and artifacts. Report operation, format, timing and memory boundaries with every result.

1. Compare fill/drain, within-tile streaming and cross-tile streaming with the same FIFO, exact outputs and ordered memory counts. The prefetch experiment requires accepted reads from tile `i+1` before both output beats of tile `i` have been written. Test the single-tile boundary, short tiles, FIFO wrap and backpressure. Use the compile-time prefetch control for hardware cost, and a serialized-issue control for the eight-chain schedule.
2. Preserve the optimized Ara system baseline and compare the packed endpoint and Ara on one real projection with matched input/output and a shared SRAM service schedule. Label physical estimates by the scope of the actual timing or power artifact. Use conditional extrapolation only with its inputs and assumptions recorded.
3. Evaluate the existing hardware-supported INT8 representation against Posit16 and ordered FP32 on disjoint windows from the same cached corpus. Use eight eligible Qwen3 windows and sixteen GPT-2 windows, each with 64 tokens. The relative perplexity margin is +0.5% and the next-token accuracy margin is −1 percentage point versus Posit16. Require both limits to hold using one-sided 97.5% window-bootstrap bounds per model. These tolerances define this experiment and are not universal deployment thresholds. Report point estimates and uncertainty separately. A failed margin check is a result.
4. Measure sensitivity to reduction length, batch size and memory service on actual projection inputs. Identify whether the batch runs reuse weights and distinguish the measured RTL and decoder computations from any system model.

The batch sweep uses Qwen3 and Gemma down projections, a 12-cycle response, batches 1, 2 and 4, and 1, 2, 4 and 8 cycles per grant. The composed decoding runs use a 32-token host-generated FP32 cache, real batch-one cached decode inputs for GPT-2 and Qwen3, plus batch four for GPT-2 at four cycles per grant. Only the first layer's linear steps are submitted to RTL. Subsequent software operations use the bit-identical ordered reference tensor after the corresponding projection has passed its hardware check. Report linear traffic and cycle sums independently of host operations. The full-K power extrapolation, if shown, holds average engine power equal to the short-K gate-replay estimate at matched batch and service settings.

The shared-system comparison has a one-cycle SRAM response. It applies the same request calendar to the AXI and direct engine ports, preserving the baseline's AXI priority. A passive observer counts accepted accesses in the fenced CSR interval. For the SRAM energy point, instantiate four of the installed Nangate45 FakeRAM macros to form a word. Assign the selected bank one enabled clock cycle per accepted SRAM access. Keep host energy and the uncharacterized SRAM terms parametric.

## Running the follow-up

The commands below run from the parent packed GEMV directory. They use the frozen traces, frozen arithmetic, and installed simulation and physical implementation tools already used by the preceding study.

```sh
python3 build.py --tag cross-tile --prefetch-tiles
python3 build.py --tag serial-chains --serialize-chains
python3 build.py --tag tile-control
python3 soc/build.py --grant-interval 1 --shared-service
python3 soc/build.py --grant-interval 4 --shared-service
python3 soc/ara_trace.py
python3 soc/build.py --grant-interval 1 --shared-service --profile
python3 soc/build.py --grant-interval 4 --shared-service --profile
python3 soc/measure_traffic.py
python3 followup/sram_power.py
```

Use the six fixture manifests in `cross_tile_sweep`, `--latency 1 12 32`, and distinct output tags with `run_matrix.py` to regenerate the paired cycle sweep. The packed firmware logs for the traffic replay are produced by `soc/measure.py` with `--shared-service`, `--grant-interval 1` or `4`, and output names `shared-real-1` and `shared-real-4`. The two Qwen fixture directories and four firmware arms are in those result files.

For the batch sweep, build `batch1`, `batch2` and `batch4` with `build.py --batch` and `--prefetch-tiles`. Then run `python3 followup/bench_batch.py`. The composed decoder script accepts `--model`, `--batch`, `--arm`, `--interval` and a result tag. Gate energy uses `map_engine.py` with the selected scheduler and batch, a `--place` checkpoint, and `power_engine.py --physical-tag <tag> --stage placement-rc --interval 1 4 --minimal`. `python3 followup/verify_followup.py` checks the named output files and reconciles the final statistics.
