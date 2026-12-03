# Method–Experiment Traceability

| Contribution | Method element | Evidence | Allowed claim | Status |
|---|---|---|---|---|
| High-throughput vector arithmetic | Four-lane DFPVU request interface and pipelined datapath | Direct and matrix RTL cycle tables | Measured DFPVU useful work/cycle within the direct-unit boundary; historical Ara ratios do not establish matched compute/numerical boundaries | DFPVU observation supported; matched speedup deferred |
| Low scheduling overhead | Near-one accepted request per cycle and six-cycle fixed matrix overhead | DFPVU matrix preset results | DFPVU approaches four useful MACs/cycle for large, fully utilized shapes | Supported |
| Posit/IEEE dual-format support | Native conversion and Posit arithmetic at the unit interface | Final supported-scope protocol and conversion workloads | Posit arithmetic and tested IEEE exchange at this unit interface; no native FP32 arithmetic or completed RVV integration claim | Supported within tested scope |
| Implementation compactness and energy boundary | Clock-bound OpenROAD PPA baseline and four-`vmfpu` Ara cost boundary | DFPVU and Ara VMFPU4 Nangate45 synthesis/floorplan/screening-CTS records | Report raw mapped cells and area under the matched library/clock/utilization policy; do not report normalized area, power, energy, or frequency superiority | Raw hardware-cost evidence available; normalized claim deferred |
| End-to-end LLM benefit | Full-model inference evaluation | Not yet available | No token/s or model-accuracy claim | Deferred |

## Review supplement evidence

| Contribution | Method element | Evidence | Allowed claim | Status |
|---|---|---|---|---|
| Correct fused Posit accumulation | Full product retained before wide cancellation | Failing old-RTL literals; supported2296/0; corrected-reference 72 real trace/long-K cases | Tested exact outputs under stated order and corrected reference | Verified finite corpus |
| Trustworthy arithmetic reference | Independent integer decoding and standard U1 rounding threshold | Two264007-case seeds plus independent84007-case seed; pristine failures retained | Corrected FMA agrees with this independent corpus; no exhaustive proof | Verified finite corpus |
| Precision tradeoffs | Identical FP32-forward input coordinates, exact dot golden | supplement accuracy protocol/CSV | Local projection error for specified formats/accumulation | Separate from task quality |
| Parameter scalability | Existing compile-time lane maximum and runtime3-bit selector | supplement lane_probe actual elaboration/Verilator logs | Only tested configurations/prefixes; no universal scaling claim | Follow per-case pass/failure |
| Usable physical timing | Actual-clock constrained implementation | supplement physical stage records | Only completed stages with their violations; no vectorless energy superiority | Physical closure remains a separate gate |
