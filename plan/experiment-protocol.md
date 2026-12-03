# Experiment Protocol: DFPVU versus Ara

## Follow-up experiments

The current report uses the frozen production RTL regenerated after the division
change. The division experiment holds its external request and response boundary
fixed across three implementations and compares raw bits, response edges, and
Nangate45 cell mapping. The full design runs real-clock placement, CTS, GRT,
checkpointed detailed signal routing, and single-corner parasitic extraction.
The electrical GRT repair and detailed signal routing are separate branches
from the original GRT checkpoint. The reports identify the checkpoint for each
electrical and timing result.

The GEMM experiment replays 74 deterministic cases on both the prior and current
RTL. The scheduler sweep changes the outstanding-request cap on the same
operand matrices. The Qwen task experiment holds model, input windows, labels
and projection replacement boundaries fixed across six arithmetic schemes.
Pooled perplexity comes from the mean token NLL. Use the per-window and per-corpus
tables to interpret variation within the sample.

The constrained Add/Mul mapping uses the same four-element external ports and
cell library for Posit32 DFPVU and FP32 FPnew. Each uses its existing adapter.
The larger Ara system experiment reports the scalar issuer, vector unit and
memory boundary with its own kernel cycle count.

See [the follow-up report](../docs/result/review_followup_20261203.md) for measured
results and unresolved implementation boundaries.

## 2026-12-03 supplement and claim boundary

The current supported scope is Posit arithmetic and IEEE data exchange, explicitly
confirmed by the user. Native FP32 add/sub/mul did not pass the value gate and is
not being added in this supplement. Historical cross-format/system-boundary cycle
ratios below remain descriptive observations, not matched numerical/compute-boundary
speedups. Four 64-bit Ara VMFPU instances expose eight FP32 element slots; instance
count alone does not establish equal scalar parallelism.

- Correctness: frozen RTL, C++/Verilator only; independent integer P32 FMA oracle,
  pristine and separately corrected SoftPosit references, preserved failure logs.
- Data: official pinned model revisions, layer 0, 128 prompt tokens; captured auto
  compute dtype is BF16 although storage is binary32. Explicit FP32-forward inputs
  for accuracy are a separate dataset. No task-accuracy or full-inference claim.
- Runs: three profiles, seven direct families, fifteen matrix shapes per profile;
  one projection per matrix, plus full K and K-1 on 4x4 outputs. Deterministic
  observations, not independent stochastic trials for confidence intervals.
- Reference validation: two seeds with 264007 cases each and an independent-review
  seed with 84007 cases. The fixed boundary corpus overlaps between seeds.
- Precision: fixed coordinates, exact dot reference, explicitly stated input
  quantization and accumulation; see the accuracy protocol and raw CSV. Calibration
  data for INT8 are separated by token from the evaluated coordinates.
- Physical: actual top clock, same Nangate45 typical library; fixed-netlist target
  sweep is diagnostic. Mapped, placed, CTS, routed and extracted stages are distinct;
  record hold/slew/capacitance/DRC failures. Do not infer power from default activity.
- Parameter robustness: elaborate existing MAX_VECTOR_SIZE=1/2/4/8/16 in isolated
  copies, then execute encoded Dot/MAC probes. No public lane semantics changed.

Raw evidence: `results/review_supplement_20261202/`; current report:
`docs/result/review_supplement_20261202.md`. Unsupported native FP diagnostics remain
replayable and excluded cases/counts are printed by the final supported-scope suite.

## Systems

- DFPVU: four-lane Posit/IEEE vector processing unit, evaluated with Verilator RTL simulation.
- Ara: `NR_LANES=4`, `VLEN=4096`, evaluated with the repository Verilator RTL testbench.

## Workloads

- Trace-derived direct cases: MAC, four-term dot product, multiply, conversion to integer, add, and narrow-format conversion proxy across Qwen3-0.6B, Gemma3-1B, and Phi4-mini.
- Matrix cases: the same fifteen Kconfig MNK presets, from `TAIL_K1` through `CUBE_128`.

## Metrics and Aggregation

- Kernel cycles and useful operations per cycle are taken from one RTL run per case.
- Speedup is `DFPVU useful-work/cycle / Ara useful-work/cycle`, equivalently `Ara cycles / DFPVU cycles` where useful work is identical.
- Results are descriptive. No mean, standard deviation, confidence interval, or significance test is reported because repeated independent runs are unavailable.

## Fairness Boundary

- Both historical configurations are named four-lane, but arithmetic slot counts
  and request boundaries differ; the historical tables do not establish matching.
- DFPVU executes Posit32 workloads; Ara executes IEEE FP32 or explicitly labeled IEEE conversion proxies. Ratios characterize implementation throughput under corresponding arithmetic semantics, not bit-identical operation latency.
- Matrix comparison uses identical MNK shapes and useful MAC counts. DFPVU correctness is checked against SoftPosit; Ara correctness is checked against the FP32 analytical result.
- No normalized area, frequency, power, energy, TOPS, or token/s claim is permitted before operation-level matching and end-to-end evaluation; raw mapped-cost observations must retain their scope and stage labels.

## Clock-Bound OpenROAD PPA Protocol

- The reported DFPVU PPA baseline uses the OpenROAD-flow-scripts `nangate45` platform, `PvuTop` top module, and a 45.0 ns target period. A real-clock 7.5 ns diagnostic run was infeasible and is not reported as an implementation-cost point.
- The SDC must bind `dfpvu_vclk` to the real top-level `clock` port. A virtual clock, a CTS run with zero clock nets, or a report with no launch/capture paths is rejected.
- The reported implementation cost includes mapped standard-cell area and count, core/die area, placement utilization, clock-tree statistics, global-routing wire/via metrics, detailed-routing DRC status, and vectorless power only when its activity assumptions are stated.
- Ara VMFPU4 may be placed beside the DFPVU mapped result because it uses synthesizable RTL, the same `nangate45` library, 45.0 ns constraint, and 55% floorplan policy. Its values are raw arithmetic-boundary observations, not normalized PPA results, because operation/format coverage remains different.
- Ara VMFPU4 screening CTS disables timing/routability-driven placement, CTS repair, and DPO. Its remaining hold/capacitance violations and lack of route evidence prohibit frequency, closure, power, energy, or physical-stage ratios.
