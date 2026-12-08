# Shared-system review follow-up

Use the completed review audit, existing experiment protocol, and RTL/ELF evidence under `results/review_system_20261203`. Finalize correctness and same-memory system cycle comparisons before integrating the P1 ablations and P2 copy edits.

- P0 measures complete GEMV execution with fenced CVA6 cycle counters, shared 1 MiB SRAM, the same integer-exact FP32 inputs and bit-exact outputs. Retain the best validated Ara FP32 kernel and include the unsuccessful serialized PPDP variant as a scheduling ablation.
- P1 verifies representable prefixes on multiple lane counts, pairs prefix masking with zero-padding and poisoned-tail controls, compares both conversion-enabled mapping and quire state update costs, and measures a second model and task. State exact format, replacement, lane, timing, and physical boundaries.
- P2 updates the existing IPDPS abstract, methods, results, and limitations. The source keeps A/B workload boundaries explicit. Compile in an isolated output directory and check all table values, eight pages, the Figure 7/8 references, and citations. Preserve the paper's existing submission format and font treatment.
