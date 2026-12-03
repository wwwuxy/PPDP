# Capability and scope audit

Required skills read: repository `AGENT.md`, research `experiment-results-planning`, research `verification`, and `verification-before-completion`. The subagent-stop guidance in `using-research-writing`/`using-superpowers` was read and respected; no additional agents were spawned.

Consumed inputs: the existing float32 exporter; official local checkpoints and the three isolated float32 traces; actual dtype sidecars; locally corrected SoftPosit source and correction/validation provenance; the existing integer-only P32 FMA oracle; primary ONNX, NVIDIA, GNU libc and Arm numerical documentation linked in the protocol. Existing auto/BF16 traces were inspected for context but excluded from golden construction. No new datasets were downloaded. No figure or model task-accuracy tool was needed because this is a local linear precision experiment.

Implementation outputs: `accuracy_kernel.cpp`, `run_accuracy.py`, `verify_accuracy.py`; protocol/traceability/schema/manifests; measured CSV/JSON; execution, export, build and oracle logs; and `results.md`. Private binaries and 1.1 GB of raw trace/sample artifacts remain under ignored `local/`. Only accuracy artifacts and the explicitly requested `.git/info/exclude` rule were edited; no RTL, csrc, shared library, runner, root config, or main report was edited.

Validation: full six-format execution; raw converter checks; fused/subnormal FP32 anchors; independent 20,008-case input posit conversion; private SoftPosit 264,007-case integer-oracle check; full post-run `verify_accuracy.py` audit. Exact commands and outputs are in the protocol and logs. Hardware checks were not run because no hardware was changed; the hardware functional path remains Verilator only.

Remaining limits: local layer-0 outputs from one repeated prompt; no end-to-end model accuracy; static INT8 and unscaled E5M2 choices; per-step P32 rounding without quire; native P32 final results without an additional IEEE32 exchange conversion; no intermediate-exception instrumentation; portable reproduction requires an available compiler/PyTorch and an appropriate Boost include path for the optional external oracle check.
