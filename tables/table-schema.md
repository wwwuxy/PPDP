# Table Schema

| Table | Purpose | Rows | Metrics | Data source |
|---|---|---|---|---|
| Direct workload comparison | Compare three trace profiles on matched useful work | Six workload families with profile ranges | cycles, useful work/cycle, throughput ratio, correctness caveat | `docs/result/llm_p32_workload_matrix_results.md`; `docs/result/ara_4lane_workload_results.md` |
| Matrix comparison | Compare the fifteen common MNK presets | Fifteen shapes | DFPVU MAC/cycle, Ara MAC/cycle, ratio | `docs/result/matrix_gemm_p32_mnk_results.md`; `results/ara_workload_4lane/matrix_workloads.csv` |
| DFPVU and Ara VMFPU4 implementation cost | Make the arithmetic-boundary provenance and comparison limits auditable | DFPVU `PvuTop`; four Ara `vmfpu` instances | target period, mapped cells/area, core/die area, utilization, physical-stage status, and prohibited PPA ratios | `docs/result/dfpvu_openroad_ppa_45ns.md`; `docs/result/ara_vmfpu4_openroad_compute_cost_45ns.md`; `docs/result/dfpvu_ara_vmfpu4_openroad_comparison_45ns.md` |

All RTL and physical values are single-run observations. No dispersion statistic is defined.

## Review supplement, 2026-12-03

| Table | Purpose | Rows | Metrics | Data source |
|---|---|---|---|---|
| Correctness, pristine versus corrected oracle | Separate hardware faults from reference faults | 21 direct +45 matrix, separately six long-K | exact mismatches, exit code, reference/input/RTL hashes | `results/review_supplement_20261202/*-runs.json`, `corrected-reference-real-trace-results.csv`, `pristine-real-trace-results.csv` |
| Final protocol and unsupported diagnostics | Prevent old matcher false positives from appearing as support | supported2296; full2298 | case count, failures, printed scope | `supported-scope-final-runs.json`, `float-matcher-fixed-diagnostic-runs.json` |
| Local format accuracy | Compare identical input coordinates, without task-quality claims | projection × format, with profile pooling | N, NRMSE, max absolute error, saturation/zero counts; quantization and accumulation explicit | supplement `accuracy/` protocol, CSV/JSON and source manifests |
| Ideal exact accumulation | Quantify per-step rounding on the same encoded P32 inputs | 4608 identical dots; per-projection/model pooling | Q−T, O−Q, I−Q, O−T, I−T, I−O exact errors; same T-energy normalization | supplement `quire_reference/`; software ideal, no hardware-quire/PPA claim |
| Physical diagnostic sweep | Establish stage-qualified timing/cost | stage × target period | area/cells, setup/hold slack, min period, slew/capacitance and DRC status | supplement `physical/` scripts/reports and logs |
| Lane parameter boundaries | Distinguish successful elaboration from numerical support | configured1/2/4/8/16 × probe | elaboration/build exits, raw expected/actual, representable prefix limits | supplement `lane_probe/` |

Current numerical tables use measured data only. Accuracy pooling must follow its
protocol; no per-case ratio averaging or confidence interval is implied. New tables
do not supersede retained historical failure logs.
