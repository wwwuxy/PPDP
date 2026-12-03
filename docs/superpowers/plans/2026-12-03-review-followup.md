# Review follow-up implementation plan

> Use the existing experiment snapshots and run each independent validation gate.

**Goal.** Address the remaining review findings with measured changes and an updated manuscript.

- Compare the current division core and a shared radix-4 quotient/remainder implementation in isolated copies. Preserve the request, response, rounding and cycle contract. Verify original and candidate with the same Verilator protocol and seeded differential cases. Map the same core boundary and compare combinational delay and cell cost before deciding whether to adopt the candidate.
- Expand synthetic GEMM operands using deterministic encoded distributions and multiple seeds. Preserve the default corpus and CLI behavior. Replay multiple tails and long chains against the corrected reference.
- Quantify scheduler ablation with real RTL accepting one independent chain versus concurrent independent chains. Compare the same operands and useful terms or explain the experiment boundary.
- Inspect the actionable eight-lane reduction fix separately from a public selector change. Keep existing four-lane arithmetic and verify existing prefix encodings using the isolated lane probe.
- Seek an actual Ara kernel run, a real next-token accuracy comparison, and a primary-source related-work and manuscript audit. Record their independent artifacts and limits.
- Verify changed source, protocol results and evidence links. Update the eight-row review status from measured results and preserve previously observed failures.
