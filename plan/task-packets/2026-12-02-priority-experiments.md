# Task Packet: prioritized experiment supplementation

- Stage: S3 experiments with S5 review gates.
- Authorization: user requested execution in priority order following the completed reviews.pdf audit.
- Controller owns: toolchain/bootstrap, Verilator baseline and fixes, experiment execution, result integration and progress records.
- Independent read-only task: check the design for reproducibility and inspect the P32 FMA/decoder/reference contract for candidate causes. No agent edits shared RTL, drivers or experiment outputs.
- Inputs: `docs/superpowers/specs/2026-12-02-priority-experiments-design.md`, implementation plan, audit report, `AGENT.md`, current hardware, drivers and fixtures.
- Output: actual experiment artifacts under `results/review_supplement_20261202/`, exact regression and minimal fixes where proven, stage-qualified summary and outstanding prerequisites.
- Required skills: paper-orchestration, experiment-results-planning, systematic-debugging, writing-plans, executing-plans, test-driven-development, verification.
- Rejection checks: no synthetic trace labeled real; no current-platform counts labeled original-profile replay; no agreement with a copied hardware model presented as an independent oracle; no inferred usable frequency; preserve all failures.
- Validation: make verilog; make config.h and make run for selected C++ Verilator regressions; fixture scripts and matrix presets; command/config/hash/exit-index checks; independent review and diff scope check.
