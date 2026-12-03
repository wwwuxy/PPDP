# Prioritized experiment execution ledger

Plan: `docs/superpowers/plans/2026-12-02-priority-experiments.md`.

Current status is in the final2026-12-03 section and `docs/result/review_supplement_20261202.md`; preceding entries are retained execution history.

- Authorization: execute the reviewed priorities; search locally and download missing original models.
- Workspace: branch `research/review-supplement-20261202`; original `.config` preserved. Source builds and configurations are isolated under `local/<phase>/`.
- Task 1 in progress: sbt 1.10.6/Chisel 6.2.0 compiled and emitted RTL through official firtool 1.62.0 using system QEMU and locally unpacked runtime. Initial missing ARM firtool failure is retained.
- SoftPosit: official revision `17d5628185b31828b10c1f910c9bf65737e83640`, native ARM64 p32 reference subset rebuilt with project flags.
- Independent exact counterexample: A=0x49a13fd1 B=0x4d7ab15b C=0xa7e323e1; exact output 0x003b304b, confirmed with compiled SoftPosit. No arithmetic RTL fix has been made yet.
- New protocol regression exercises two cancellation tuples in every active lane and ordered Dot; real baseline compilation is running.
- Tool diagnosis: `verilator_install` lacks runtime includes; the complete existing `verilator_src` build is used instead, with explicit VERILATOR_ROOT. Failed bootstrap runs remain in logs and run indices.
- Models: original three model directories were absent locally; fixed official revisions are being downloaded. No old-profile rerun has been claimed.
- Ruling: use a new source branch and isolated per-phase builds instead of moving user changes into a new worktree; no source/API boundaries change. This preserves pre-existing review documents and configuration.
- Ruling: the protocol driver hardcoded /root/SoftPosit include was replaced by the existing configured include path; no reference arithmetic semantics changed.

Remaining gates: baseline numerical failure; minimal fix and green regression; fixtures/matrix/real trace; fair Ara; timing; accuracy/robustness; final review.

## First P0 milestone verified

- Baseline actual RTL: 2,277 protocol cases, ten added cancellation mismatches; all old cases had zero mismatches. Full log and frozen old RTL/binary retained.
- Minimal FMA fix: widen full product to 128 bits before normalization; generated RTL rebuilt successfully.
- Fixed actual RTL: 2,277 protocol cases, zero mismatches. Fifteen synthetic matrix shapes and both trace fixtures pass on the same RTL SHA256 be51845931df14f5d7c06d5a1d1b59cfda223ed1fa80fe386a95eaaf3758db51.
- Additional observed failures corrected: C++ structural guard treated SV numeric apostrophes as character literals; added numeric-literal fixture failed first, then parser fixed. Dot shell fixture assumed six modules while metadata contains seven; fixed expected 28 vectors/112 terms after observing stale-oracle failure.
- Utilization regression failed on old MAC binary (K=2 incorrectly 1.0); fixed driver and K=8 fixture now pass (K=2 0.5). Historical derived table values and pass/fail summary corrected without changing measured cycles or failures.
- Tooling: isolated HTTP range downloader independently passed 14 local-HTTP tests and an official config.json fetch; model downloads restarted with exact revisions, range-resume and complete hashes. Existing HF environment credentials authorize Gemma; no credential values are logged.
- Ruling: prepare flat RTL emission because actual native Yosys read failed on TOK_STRUCT and no read_slang frontend is loaded. DFPVU_PRESERVE_AGGREGATE defaults to all; none is an experiment-only compiler setting. The new variant requires the full Verilator protocol check before synthesis. This changes emission syntax, not arithmetic or top-level semantics.
- Remaining P0 dependency: original-profile real inputs have not yet been replayed; no historical model failure is marked fixed. Ara source/dependencies and native synthesis preparation continue while the required model files download.

## 2026-12-03 continuation (supersedes pending statuses above)

- All three official model revisions downloaded and full hashes verified. New
  layer0/128-token traces captured; `auto` computes in BF16, regardless of f32
  storage. Original historical trace bytes remain unavailable.
- Pristine-reference matrix reruns reproduce every historical row's mismatch
  count: 787+266+458=1511/84570. An independent exact FMA counterexample identifies
  a second root cause in SoftPosit's sticky handling, not another RTL mismatch.
- Original reference remains untouched; a copied correction and its patch are
  explicitly labelled non-pristine. Integer-only standard-U1 validation: corrected
 264007/0 for each of two seeds, pristine1898 failures on seed1. Independent reviewer
  added a new84007-case seed: corrected0, pristine581; logs copied to
  `independent-review/`.
- Corrected reference: all21 direct +45 matrix +6 full-K/K-1 cases pass, using one
  flat RTL SHA f3e228092aaf39ae411cd616a227ec4a719d0be9c17eb98881c8840bccdc97a1.
  `summarize_correctness.py` validates manifests and generates the72-case CSV/JSON.
- The old matcher falsely accepted two floating add/sub routing cases. A real
  matcher red test failed, the checker was corrected, and full diagnostic2298/2 is
  preserved. User explicitly selected Posit arithmetic +IEEE exchange scope;
  default prints exclusions and checks2296/0. Unsupported diagnostics remain
  replayable via `--include-unsupported-fp-arithmetic`.
- Independent native FP32 G0 add/mul fails value checks for every one of24016
  scalar outputs per calendar, across four calendars; no FP32 speedup generated.
  Ara source/dependencies pinned; four64-bitVMFPU instances are eightFP32 slots.
- Independent review checked source/input/config/RTL/binary/reference hashes,
  patch byte reproduction, protocol replay and new-seed oracle. No blocking issue;
  its report-staleness finding was resolved in the current result report.
- Tool tests:38 downloader/runner plus9 exporter tests pass with correct
  PYTHONPATH. Initial wrong-import invocation failures remain in their log.
- Physical frontend: locally built plugin-enabled Yosys0.44 +compatible Slang reads
  full RTL. Default ABC run stopped after >4hours without mapped result, Yosys exit1/ABC exit143;
  bounded no-share/fast mapping is running, with no area/frequency claim yet.
- Accuracy and1/2/4/8/16 parameter probes use isolated directories/libraries.
  Early1/2/4 encoded Dot/MAC probes pass; larger configurations are still measured.

Outstanding gates: physical stage-qualified results, finalized local-format
accuracy and parameter results, their independent review, and updated final claims.
End-to-end model/task/RVV and activity-based energy evidence are not established.

## Additional P1 measurements and physical budget

- Six-format local precision completed:18 projections,4608 identical coordinates
  per format,27648 output rows. All-format pooled NRMSE: P32 4.715e-8;
  FP32-FMA 6.295e-7; BF16 1.144e-3; FP16 1.475e-4; E5M2(scale1)5.366e-2;
  INT8/INT32 4.620e-2. This is software local-dot accuracy, not task quality.
- Independent review reconstructed every coordinate/scale and4608 exact dot
  references, recomputed54 P32 and216 floating ordered-dot predictions, and checked
  all108 projection/24 pooled counter rows. All agree. Evidence copied to
  `independent-review/`; input-conversion clamp wording corrected.
- Additional hardware checks are now running on the explicit FP32-forward
  accuracy inputs, still using the existing Posit path. This addresses the new
  finer input distribution; it does not add native FP32 arithmetic.
- Actual8-lane elaboration/build succeeds, but Dot/MAC probes fail when active
  prefix exceeds4: full8 ones gives Dot4 instead of8 and FMA5 instead of9.
  No lane semantics changed;16-lane experiment still in progress.
- Bounded no-share/fast synthesis timed out at1200s, exit124, before mapped output.
  A separate900s structural-hashing fallback omits optional post-techmap fixed-point
  merging and writes coarse/pre-ABC checkpoints. No physical frequency claim yet.
- A separate cross-format arithmetic-unit experiment is being built: original
  P32 Add/Mul versus FPnew32x4 under equal source/sink calendars, exact-integer
  control domain plus actual snapshots, each checked against its own oracle.
  This preserves the native-FP32 G0 failure and does not claim complete Ara fairness.

## 2026-12-03 final measured status

- Scope remains Posit arithmetic and IEEE exchange. No native FP32 or public lane
  extension. The original .config hash is unchanged.
- 150 real-input cases pass under the independently validated corrected reference.
  Each dtype/profile has 7 direct, 15 matrix, 2 attention long-K and 1 all-linear
  full-K run. The latter cover 576 outputs and MLP K=8192. Pristine-reference and
  old-RTL failures are preserved, not rewritten as passing.
- Completion replay: supported protocol 2296/0, exit0; full diagnostic 2298/2,
  exit1 as expected. All 47 tool tests pass. Native-FP32 G0 remains failed.
- Six-format local accuracy and ideal exact accumulation are complete. On 4608
  shared coordinates, ideal single-round P32 total NRMSE is 2.6815e-9 versus
  ordered 4.7146e-8, ratio17.58. No real quire or hardware-cost claim is made.
- Cross-format unit observation: 480 native runs, zero data/protocol errors.
  Long exact ADD takes 1030 cycles on both; random differences include 6/8 buffer
  capacities. This does not establish full-Ara or native-FP32 speedup.
- Lane probes: 1/2/4 pass20 cases; 8-lane has8 failures among16. Both 16-lane
  emitter attempts hit900s without functional results. No lane semantics changed.
- Physical mapping and tied stages complete through GRT. At45ns the tied setup
  WNS is-27.418711ns, hold margin+0.081602ns, register-period estimate72.42ns;
  93 electrical violations remain. Empty-PG classification is guarded by zero
  pin/wire assertions; no connected net or instance is hidden.
- Actual detailed routing reached optimization but hit900s (exit124, elapsed
  901.412s). No final routed checkpoint or DRV count exists; partial iteration
  counts are not final DRC. Old command/bootstrap/repair failures remain visible.
- Independent review checked 3730 correctness hashes, 117 lane/physical hashes,
  exact precision/oracle/calendar data, all4608 ideal sums and roundings, and161
  terminal artifact hashes. Signed/encoded errors agree; physical signoff is not
  implied. Evidence is preserved under independent-review/.

Remaining: 8-lane reduction coverage, 16-lane behavior, division critical-path and
physical closure, optimized full-Ara/RVV experiments, task quality, activity-based
energy, real quire PPA, manuscript figure and novelty verification. No unrun gate
is marked passing. The unified result report links both experiment directories.
