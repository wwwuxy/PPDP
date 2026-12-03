| Question | Experiment | Evidence | Allowed claim |
|---|---|---|---|
| Effect of intermediate P32 rounding | Same encoded-input dot, ordered FMA versus exact product accumulation then one final P32 rounding | dots.csv, per-projection.csv, pooled.csv, two verification JSONs | Local numerical error difference under the fixed samples and order |
| Input encoding versus accumulation error | Q−T, outputs−Q, outputs−T with a shared T energy denominator | Exact integer T/Q, output encodings, error columns | Decomposition of this experiment's local error |
| Quire hardware tradeoff | Not implemented or measured | Explicit scope restriction | No capacity, PPA, clock or energy inference |
