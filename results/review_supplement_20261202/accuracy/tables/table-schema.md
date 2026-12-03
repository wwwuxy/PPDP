| Table | Purpose | Rows | Metrics | Data source | Owner |
|---|---|---|---|---|---|
| per-projection.csv | Inspect every model projection and format | model × projection × six formats; N=256 each | SSE, reference sumsq, NRMSE, max/mean absolute error, zero/nonfinite/clipping counts | dot-results.csv, exact raw inputs | run_accuracy.py |
| pooled.csv | Compact magnitude-weighted model/all-model summary | (three models + ALL) × six formats | sqrt(pooled SSE/pooled reference sumsq), max/mean absolute error, summed counts | per-projection.csv | run_accuracy.py |
| dot-results.csv | Recalculate numerical errors | model × projection × 256 coordinates × six formats | raw output bits, exact golden integer, exact error converted to binary64, INT8 scale/accumulator | local raw f32 traces and samples/*.npz | run_accuracy.py |

This deterministic input experiment has one run and no independent-run uncertainty estimate. NRMSE aggregation pools squared errors and reference energy before normalization. It does not average per-projection NRMSE. There are no placeholder or mock data files.
