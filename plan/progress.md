# Progress

## Current Stage

S3/S5: experimental-results comparison, paper-facing OpenROAD analysis, and review.

## Decisions

- Target venue: IEEE IPDPS.
- Primary language: English; a Chinese companion version is also required.
- Main argument: RVV-compatible high-throughput Posit/IEEE dual-format computation with low scheduling overhead.
- Evidence boundary: four-lane RTL cycle results plus raw OpenROAD mapped-cost observations for PPDP and Ara VMFPU4. Normalized PPA ratios remain prohibited.

## Status

- Scope and section structure confirmed by the user.
- Experiment protocol, traceability map, table schema, and task packet created.
- Numerical ratios recomputed from the verified PPDP and Ara results.
- English and Chinese comparison drafts written under `docs/result`.
- Spec-compliance and quality reviews passed.
- A clock-bound 45 ns OpenROAD PPA baseline is available for PPDP. Four Ara VMFPU instances now provide a closer arithmetic-boundary mapped-cost reference under the same Nangate45/45 ns/55% policy. Both designs retain explicit stage and semantic limits, so the paper reports no normalized PPA ratio.



### Capability-use audit

- Required skills: paper orchestration, research brainstorming, experiment-results planning, statistical analysis, writing core, and verification.
- Skills actually used: all required skills above.
- Inputs consumed: PPDP direct workload results, PPDP matrix results, Ara four-lane Markdown/CSV results, and Ara kernel structure.
- Inputs not used and why: host simulator wall-clock speed was excluded because it does not represent target hardware performance; stale diagnostic matrix data were excluded in favor of the corrected final run.
- Artifacts produced: English and Chinese comparison sections, experiment protocol, traceability map, table schema, task packet, and two review records.
- Verification run: recomputed all direct and matrix ratios; confirmed the 6.873921 matrix geometric mean; confirmed fifteen matrix rows per language; checked bilingual ratio consistency; scanned for unsupported PPA/statistical claims and mechanical Chinese transitions.
- Remaining risk: single-run cycle data, non-identical Posit32/FP32 semantics, unresolved PPDP MAC and Gemma Dot exact mismatches, no common-flow PPA, and no end-to-end application result.

### PPDP–Ara VMFPU4 OpenROAD documentation audit

- Required skills: paper orchestration, experiment-results planning, writing core, peer review, and verification.
- Skills used: experiment planning defined the source/claim boundary; writing core guided paper-facing bilingual prose; peer review checked scope, numerical consistency, and scientific wording; verification required source scans before submission.
- Inputs consumed: the PPDP and Ara VMFPU4 Nangate45 records and the existing passing four-lane direct-workload and matrix-cycle records.
- Inputs excluded: complete-Ara OpenROAD data, trace MAC and Gemma-dot correctness-failure rows, default-activity power, physical-stage timing, and all unsupported normalized PPA claims.
- Artifacts: bilingual OpenROAD comparison pages, protocol/traceability/schema updates, task packet, and two review records.
- Verification: source values and deltas were literally scanned in both pages; all linked source pages exist; obsolete full-Ara result names are absent; staged diff has no whitespace errors. No Markdown-lint configuration is present, so structural review was manual.
- Remaining risk: operation-set and arithmetic-semantic non-equivalence, incomplete physical closure, vectorless power, and no end-to-end model measurement.

### IPDPS 2027 paper revision guide

- Stage: S5, evidence-bound manuscript revision planning and submission-risk review.
- Required skills: paper orchestration, writing core, peer review, and verification; bounded-design approval was obtained before drafting.
- Skills actually used: paper orchestration established the task packet and review gates; writing core controlled Chinese academic phrasing and Markdown structure; peer review separated supported claims from reviewer risks; verification checked source values, local links, venue requirements, and worktree quality.
- Inputs consumed: maintained PPDP/Ara workload and OpenROAD summaries, the experiment protocol, traceability map, table schema, and official IPDPS 2027 CFP/reproducibility pages.
- Inputs not used and why: stale workload attempts, host simulation wall time, vectorless power ratios, and obsolete full-Ara PPA evidence do not support the allowed claims.
- Artifacts produced: `docs/result/ppdp_ipdps_paper_revision_guide_zh.md`, its task packet, and two review records.
- Verification run: checked status and mismatch counts, GEMM throughput, Ara comparison values, mapped cells/area, physical limitations, local links, headings, placeholders, writing style, and whitespace.
- Remaining risk: the manuscript has not yet been reviewed against this guide; literature novelty and citations remain outside this deliverable; ignored raw logs should be packaged before artifact release.

### 2026-12-02 reviews.pdf gap audit

- Stage: S5, read-only technical review against all three reviewers; no RTL, driver, historical-result, or manuscript changes.
- Required skills: using-research-writing, paper-orchestration, peer-review, and verification.
- Skills actually used: all four; two independent read-only audits informed the controller report, followed by separate spec and quality reviews of that report.
- Inputs consumed: the complete five-page `reviews.pdf`, current Chisel and C++ sources, trace generators, maintained workload/PPA tables, Ara CSVs, trace metadata, run indices, experiment protocol, and historical revision guide.
- Inputs not used and why: the submitted manuscript and figure sources are absent; the indexed simulation logs and cited OpenROAD work directories are absent locally; `/root` dependencies are not readable; external literature was not independently searched. No missing raw artifact was treated as verified.
- Artifacts produced: `plan/task-packets/2026-12-02-review-gap-audit.md` and `plan/review/2026-12-02-review-gap-audit.md`.
- Verification run: `pdfinfo`/`pdftotext`; source line inspections; Python assertions over all 45 trace rows, all 15 synthetic rows, direct run indices, and report links; local artifact-existence checks; whitespace and worktree-scope review. An initial verification script used an incorrect synthetic-column index and was corrected before the assertions passed.
- Verified findings: the matrix detail table has 20 PASS/25 FAIL and 1,511/84,570 exact mismatches (1.7866856%), agreeing with the PDF; the old summary's 19/26 count is incorrect. Eighteen trace lane-utilization entries disagree with the documented formula, and the driver computes a ratio that is identically one for nonempty workloads. All 22 indexed direct-run/replay logs are absent locally. All 13 report links resolve.
- Review gates: spec review passed; arithmetic/statistics/claim-boundary quality review passed. These gates validate this report, not the underlying unrerun hardware experiments.
- Remaining risk: no same-input current-RTL rerun or arithmetic root-cause diagnosis; no raw-log/physical-report revalidation; unequal Ara execution boundaries; no usable frequency, workload energy, model-quality comparison, or multi-lane proof; submitted figures and literature novelty remain unverified.

### 2026-12-03 prioritized review-supplement experiments

- Stage: S5 experimental evidence integrated; functional finite-corpus gate passed,
  matched-system/usable-frequency/energy gates remain unestablished.
- Required and used skills: research workflow/orchestration, experiment planning,
  peer review and verification; superpowers planning, systematic diagnosis, TDD,
  isolated execution, independent parallel tasks and code review. No Scala tests.
- Inputs: five-page reviews, source/configuration, official pinned three-model
  checkpoints and hashes, BF16/explicit-FP32 captures, independent standard-U1
  reference, pristine/corrected SoftPosit, fixed Ara/FPnew, Nangate45 and native tools.
- Not treated as verified: old missing trace bytes/raw physical checkpoints, full
  submission source/figures, full RVV system, task accuracy and workload energy.
- Changes: full-product FMA fix, exact literal regressions, result matcher guard
  and explicit unsupported native-FP scope, utilization/count corrections, dtype
  provenance, reproducible download/run/reference and experimental scripts.
- Verification: make verilog and Verilator/C++ regressions; 2296 supported protocol
  cases and150 real-input cases pass under independently validated corrected oracle;
  full native diagnostic2298/2 retained. Fresh47 tool tests and completion replay
  pass their expected conditions; all six-format/ideal-reference/event verifiers
  pass. Independent reviewers found no blocking issue in measured claims.
- New measurements: 480 cross-format unit runs; six-format4608-dot accuracy; ideal
  exact accumulation with17.58x lower local NRMSE; MLP full K8192; lane1/2/4 pass,
  lane8 reduction failures and two lane16 elaboration timeouts.
- Physical: real-clock TT mapped/place/CTS/GRT sweeps, standard tie-cell realization,
  nonempty timing-path guards. Tied45ns GRT WNS-27.418711ns,93 electrical violations;
  detailed-route900s timeout with no finalDRV/checkpoint. No frequency/energy
  superiority claim. Partial route counters remain labelled intermediate.
- Preserved state: original .config hash unchanged; no native-FP32 extension or
  public lane/encoding/opcode change; initial user files and historical failures
  retained. Large builds/models excluded locally; no generated RTL committed.
- Artifacts: docs/result/review_supplement_20261202.md, both dated results folders,
  corrected claim traceability/table schema, and independent quality-review logs.
- Remaining implementation work: lane8 reduction and lane16 verification, division
  timing/physical closure, full-system/kernel and task/energy evaluation, real
  quire implementation cost, and manuscript figures/novelty evidence.

### 2026-12-03 review follow-up

- Adopted the 29-bit quotient plus exact sticky radix-4 divider. Differential replay matched all 18,432 requests and response wait cycles. Isolated core mapping compared the original, full-width recurrence and retained-bit recurrence.
- Production RTL passed 2,296 protocol cases, both MAC/Dot fixtures, 15 original GEMM shapes, 74 expanded distribution/scheduler cases and 150 three-model trace runs. The expanded cohort checked 2,845 outputs, including K=8192.
- Full-design 45 ns GRT setup WNS improved from −27.418711 ns to +25.484507 ns. A separate electrical repair and incremental GRT pass reported zero electrical violations. Detailed signal routing from the pre-repair checkpoint reached zero DRVs, with connectivity and antenna checks passing. Extracted 45 ns setup and hold slacks were +24.823418 ns and +0.072432 ns. Extracted electrical checks found 602 capacitance and four slew violations.
- Ara four-lane RTL executed six 128×256 GEMV programs with 128 exact outputs per program. The FP32 reduction-axis kernels took 234,477 and 153,579 cycles for VL=4 and VL=128. The same FP32 input yielded 8,198 direct-drive PPDP cycles and 128 exact outputs.
- The Add/Mul endpoint mappings use the same Nangate45 cell library and external ports. Qwen3-0.6B teacher-forced tests verified six arithmetic variants at identical projection boundaries and labels. Paper sources and the compiled eight-page draft incorporate these results and the prior-work comparison.
- Evidence and open boundaries are in docs/result/review_followup_20261203.md. The wide-lane repair is awaiting confirmation of the runtime selector scope.

### 2026-12-03 shared-system and parameter follow-up

- P0 measured three signed dyadic GEMVs on the same CVA6/SRAM model. With cycle counters enclosing dispatch through output stores, Ara unordered VL 128 took 4,669, 29,299, and 95,347 cycles. PPDP took 2,330, 17,051, and 66,401 cycles. All outputs passed bitwise comparison. The measured serial-to-streamed PPDP change was 33,557 to 17,051 cycles at 128×256.
- P1 fixed ordered Dot/MAC slices while preserving the three-bit prefix encoding. Eight and sixteen lanes each passed 16 exact and 2,048 differential cases. Sixteen lanes used diagnostic emission with optimization and module deduplication disabled. Four-lane regression and full-K trace replays passed after the source change.
- P1 added verified active-prefix, format exchange, and single-lane quire update ablations, plus Gemma next-token and fixed MMLU sensitivity tests.
- P2 integrated the new evaluation into the existing eight-page IPDPS draft. Evidence and implementation boundaries are recorded in `docs/result/review_system_20261203.md`.

### 2026-12-03 IPDPS figure rebuild

- Rebuilt all eight existing figures, including the pipelined arithmetic and shared-memory system overview. Added four manuscript figures for GEMV cycles, design ablations, task sensitivity, and physical implementation. A separate figure shows the measured quire depth comparison.
- The updated manuscript has nine pages. Figures 7 and 8 retain their earlier numbering and scope. Rechecked figure labels, rendering on the IEEE pages, and archive input hashes. The unpacked figure bundle reproduced all 39 PDF, SVG, and 450-dpi PNG exports byte for byte.
- Figure sources and experiment provenance are in `paper-latex/ipdps/figures/data-manifest.md`. The manuscript, figure bundle, and verification record are in `results/review_figures_20261203/`.

### 2026-12-06 PPDP name

The local checkout, README, build configuration and current manuscript sources use PPDP (Packed Posit Decoder Projections). The previous local path resolves to this checkout for archived absolute paths. The current OpenROAD flow uses the PPDP clock and design names. Clock guards and reference-manifest readers can consume the older archive identifiers.

`make verilog` emitted `PvuTop.sv` in an isolated copy. `make config.h` and `make run` completed 2,296 Verilator protocol checks with zero mismatches. OpenROAD clock constraint and runner tests passed, as did 28 Python tests for PPA summaries, workload generation and correctness tooling. The matched-quality archive verified all 72 artifact checksums.
