# Priority Experiment Supplement Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Supplement the review gaps in priority order with reproducible hardware experiments and evidence-backed fixes.

**Architecture:** Preserve the existing Chisel/Verilator/SoftPosit semantics. Establish a baseline and failing arithmetic cases before changing RTL; use independent build directories and keep raw evidence. Dependent performance and physical claims wait for a correct measured version.

**Tech Stack:** Scala 2.13.12, Chisel 6.2.0, sbt 1.10.6, Verilator C++, SoftPosit; locally installed Yosys/OpenROAD for subsequent gates.

**Spec:** `docs/superpowers/specs/2026-12-02-priority-experiments-design.md`.

## Global Constraints

- Functional tests use Verilator and C++ only; preserve raw encoded inputs and expected outputs.
- Preserve pre-existing working changes and historical experimental records.
- Do not change top-level I/O, opcode, numeric encoding, runtime selector or lane semantics without the confirmation required by `AGENT.md`.
- Store actual logs/configuration and versions under `results/review_supplement_20261202/`; no invented or substituted old-profile results.
- Root cause first; regression fails before an arithmetic fix and passes after it.

## Review Focus

- Near cancellation and rounding ties: compare exact raw P32 results with SoftPosit.
- Zero/NaR/extreme exponents: exercise existing protocol and new targeted cases.
- Tail and dependency: include K=1/2/3/5/63/65 and longer chains; count physical lane capacity correctly.
- Trace provenance: label fixture versus real model, model revision, dtype, selected coordinates and hashes.
- Claims and failure recording: missing dependencies or nonzero exit codes must remain visible; never infer timing or model quality from cycle counts.

### Task 1: Rebuild a reproducible local baseline

**Files:** experiment environment and raw logs; local dependencies under `results/review_supplement_20261202/local/`; configuration copies outside the user's `.config`.
**Interfaces:** produces fixed dependency versions, generated `PvuTop.sv`, and baseline Verilator binaries/logs for Task 2.

- [x] Locate and record available tools, host architecture and model data.
- [x] Obtain/build the reference library and missing elaboration tools locally; record revisions.
- [x] Run `make verilog` through the existing sbt build and inspect emission.
- [x] Select existing protocol/MAC regression, `make config.h`, then `make run` in an isolated build directory; retain command, config, exit status and full log.

### Task 2: Reproduce and correct arithmetic and metric failures

**Files:** `csrc/main_pvu_protocol_regression.cpp`, exact vectors in `test_src/`, relevant arithmetic source after diagnosis, `csrc/main_qwen3_p32_mac_workload.cpp`, affected result summaries.
**Interfaces:** consumes Task 1 binaries/reference, produces failing operand tuples then a verified fixed RTL revision and accurate lane metrics.

- [x] Replay available fixtures and sample exact raw P32/trace inputs; retain the first differing operands and intermediate accumulators.
- [x] Add the minimal encoded regression and observe its failure against baseline RTL.
- [x] Compare against SoftPosit and exact arithmetic to isolate one cause; change only the identified internal logic.
- [x] Re-elaborate and run the targeted case, full selected protocol regression, MAC fixture and the fifteen synthetic shapes.
- [x] Add a tail-utilization behavioral check, observe the current incorrect value, fix the denominator, and verify it.
- [x] Correct summary counts as historical-table corrections; append new results rather than rewriting old failed measurements as passing.

### Task 3: Corresponding Ara performance experiments

**Files:** matched experiment input/runner and versioned CSV/logs; protocol supplement.
**Interfaces:** consumes a correct Task 2 version; produces common-boundary cycle results and documented operation/dtype matching.

- [x] Locate/fetch the pinned Ara source and its required toolchain.
- [ ] Exercise common FP32 operations and realistic VL choices with equal operand/response supply; retain full processor kernels separately.
- [ ] Verify both outputs before computing throughput; save cycle attribution and optimized kernel comparison.
- [x] Report unresolved boundary differences explicitly; do not invent a surrogate Ara result.

### Task 4: Timing and physical experiments

**Files:** clock-sweep configurations, timing reports, gate/stage status and summary.
**Interfaces:** consumes the fixed RTL/operation boundary; produces stage-qualified periods, critical paths and area.

- [x] Validate actual clock binding and usable local synthesis/physical dependencies.
- [x] Run a bounded common-library timing sweep and preserve failures and critical paths.
- [ ] Compare work/second only where frequencies are justified at comparable stages; record DRC/hold/capacitance status.
- [ ] Add activity-based power only if compatible workload activity and analysis support exist.

### Task 5: Precision, robustness and evidence integration

**Files:** fixed-input accuracy records, longer-chain/seed/stall results and experiment summary under `docs/result/`.
**Interfaces:** consumes Task 2's correct implementation and provenance; produces accuracy tradeoffs and updated claim/evidence map.

- [x] Recompute explicitly FP32/high-precision references from identical inputs; record model and operation dtype.
- [x] Evaluate format alternatives with stated quantization/scaling and accumulation semantics; keep software-reference accuracy separate from hardware support claims.
- [x] Run longer K, multiple encoded distributions and handshake stalls; prepare any interface changes separately for required confirmation.
- [x] Update result tables, traceability, progress and remaining work using only actual measurements.
- [x] Run relevant checks and obtain independent final review; do not mark unrun stages complete.

## 2026-12-03 scope ruling

The native-FP32 value gate failed. User explicitly chose to retain Posit arithmetic
and IEEE exchange rather than add native FP32 add/sub/mul. Task3 matched-FP32
throughput steps therefore remain uncompleted; no ratio may be filled from failed
cycles. Any cross-format arithmetic observation needs its own explicit protocol and
precision boundary. Reference arithmetic was separately corrected and independently
validated; the final supported protocol is2296/0, full diagnostic2298/2.

Task4 completed mapped/place/CTS/GRT stage diagnostics and fixed-netlist sweeps;
45ns remains negative and usable frequency/energy ratios remain unestablished.
The tied signal-routing attempt is separately bounded and retains earlier failures.
Task5 completed six-format accuracy, ideal single-rounding reference,150 trace/full-K
cases and lane probes. Eight-lane behavior fails above prefix4;16-lane elaboration
hit both per-attempt limits. Independent reviewers checked these finite results.
A separate480-run P32/FPnew cross-format observation passed; it does not replace the
failed native-FP32 gate or an optimized full-Ara-system experiment.
See the execution ledger for raw evidence and the final routing-stage status.

Final bounded routing outcome: the tied signal-router ran actual optimization but
hit900s, exit124; there is no finalDRV/checkpoint. Task4 timing/power superiority
steps remain uncompleted. All150 correctness,480 cross-format, six-format and
ideal-accumulation measurements, including failures, are integrated in the report.
