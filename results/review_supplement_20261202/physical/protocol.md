# Bounded physical diagnostic protocol

Scope: the complete corrected four-lane `PvuTop`, including division, exchange,
control and existing unvalidated native-floating paths. No RTL operation is removed
or made constant to reduce cost. This is not a matched FP32 baseline or an Ara PPA
comparison. Sources and generated RTL are not edited by this flow.

Frontend: locally compiled plugin-enabled Yosys 0.44 and compatible Slang. The first
default synthesis/ABC attempt produced no mapped result after more than four hours
in ABC; its log, Yosys exit1/ABC subprocess exit143 and explicit termination reason
are retained. The bounded
attempt uses `synth -flatten -noabc -noshare` and `abc -fast`, with a 20-minute command
limit and a pre-ABC RTLIL checkpoint if that stage is reached. Fast mapping trades
optimization quality for bounded runtime; results cannot be compared to prior
flow-optimized numbers as an area improvement/regression without controlling flow.

The bounded standard synthesis attempt reached statistics but timed out at1200s
before writing its post-synthesis checkpoint (exit124). A third, separately logged
`synth-structural.ys` attempt has a900s budget. It retains the same coarse synthesis,
techmap, constant folding, clean, flop mapping and ABC fast mapping, while omitting
the optional post-techmap Yosys fixed-point `opt_merge` pass; ABC still performs
structural hashing. This is a diagnostic flow choice, not an RTL simplification.
It writes both coarse and pre-ABC checkpoints to avoid repeating completed work.

That structural attempt completed ABC but `check -assert` could not recognize
technology-cell pin directions because the Liberty blackboxes were not imported.
The614 reported undriven bits were boundary outputs, not evidence for inventing
zero tie-offs. `synth-from-checkpoint.ys` imports the same Liberty with
`read_liberty -lib`, recovers the checkpoint, and passes hierarchy/driver/generic
cell checks. Its mapped cost is453231 cells and508852.148003um^2.

Library: local OpenROAD test Nangate45 typical liberty, technology/cell LEFs, tracks
and RC definitions, all hashed. Timing uses a real clock on top port `clock`,
45ns implementation target, 20% target-period input/output delay, false paths from
reset and the clock port as defined by the existing project SDC. No PVT sweep,
package/PDN analysis, activity power or extracted-signoff accuracy is implied.

`run_physical.py` records each command, input manifest, exit, elapsed time and log
hash. It stops after a failure and preserves earlier checkpoints. Per-command
implementation budget defaults to900s. Stages:

| Stage | Operations | Permitted observation |
|---|---|---|
| mapped | fixed mapped netlist, ideal clock, no wire RC | cell area/count and diagnostic cell-delay paths |
| floorplan | 40% utilization, square core,10um margin, actual clock and IO pins | geometry and constraints only |
| place | density0.50, placement-RC, slew/cap repair, legal placement | placement-estimated setup/hold and electrical checks |
| CTS | real clock tree, propagated clock, placement-RC, timing repair | clock sink/buffer counts, stage-qualified timing |
| global route | metal2–10 signal/metal6–10 clock, RC estimated from global routing | routing-estimated timing and congestion |
| detail route | signal routing, raw DRC count | completed routing/DRC status only; no extracted-RC frequency |

Fixed-netlist sweeps at7.5/20/45/60/100ns change only timing constraints and IO
budgets; they do not repeat synthesis or physical optimization. Report both overall
setup/hold slack and register-to-register minimum period, with critical paths and
constraint checks. These are diagnostics, not independently closed implementations
at every target. A positive setup slack does not establish physical closure if
hold, electrical, routing, extraction or DRC gates remain unresolved.

## Actual stage outcomes and separate tie-cell attempt

The initial mapped/floorplan/place/sweep stages completed. Setup repair after CTS
timed out at900s; its log remains an explicit exit124. A separate screening run
retained CTS without setup repair and completed GRT:45ns setup WNS−27.403711ns,
hold margin+0.083181ns, remaining maximum-capacitance violations. Its minimum-period
estimate72.40ns is diagnostic, not a closed frequency.

Detailed routing initially rejected deprecated bottom/top command flags, then
rejected logical constant `one_` marked POWER. Both failures remain recorded.
The standard `hilomap` maps constant bits to LOGIC1_X1/Z and LOGIC0_X1/Z, without
changing RTL values. This netlist and corrected command syntax are isolated in
`results/review_supplement_20261203_tied_ppa/`, with its own immutable manifests,
stage logs and checkpoints. It retains the same45ns target/library and omits
unbounded setup repair; any completed routing there is still a diagnostic with
no PDN/extracted-RC/signoff or power claim.

Timing-boundary guards were independently pre-reviewed and exercised on actual
OpenSTA fixtures. The legacy virtual-clock check exited0 incorrectly; the new
guard rejects virtual clocks, unconstrained outputs and missing register paths,
while the valid fixture exits0. Fresh log creation is exclusive. The first guard
fixture attempt omitted required technology LEFs and failed before its gate;
the corrected v2 fixture and all original failures are retained.

Reproduction from repository root (after local tools are restored): run the
recorded mapping script with Yosys+Slang, check that script's `.exit`, then execute
`python3 results/review_supplement_20261202/physical/run_physical.py`. Keep a new
experiment directory/index for changed inputs or scripts; do not overwrite a
failed run as successful.
