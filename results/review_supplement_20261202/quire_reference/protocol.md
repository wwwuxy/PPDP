# Ideal exact-accumulation software reference

Locked before running this supplement on 2026-12-03. Reuse the 18 × 256 = 4,608 sampled coordinates and raw binary32 words from `../accuracy/local/samples/`. Do not re-export a model or alter the six-format accuracy CSVs.

For each coordinate, let T be the mathematically exact dot of the original captured binary32 words (integer units 2^-298). Encode both operands to P32(es2) using the **same existing accuracy encoder**, verify every encoded word against an independent integer encoder based on the existing standard-based oracle, and retain the complete encoded operand arrays. Let Q be the mathematically exact sum of all products of these encoded posit values (signed integer units 2^-240). Let O be the already measured ordered P32 fused-MAC output and I be Q rounded **once**, at the end, to P32 using Posit Standard 2022 §4.1, including virtual n+1-bit U1 threshold and ties to even. Q=0 rounds to zero; finite nonzero results outside the representable range clamp to minpos/maxpos. No binary32 output conversion is added.

Report the error decomposition Q−T (input encoding), O−Q and I−Q (accumulation/final rounding), O−T and I−T (total), and I−O (output difference). All NRMSEs use the **same denominator**, sqrt(sum(T²)), for direct decomposition comparison; max absolute errors use the same coordinates. Pool squared errors and T energy before normalization, never average NRMSEs. Preserve exact T and Q integers, both output encodings, coordinates, seeds, all file hashes, and signed sum / maximum absolute prefix / maximum product in 2^-240 units. Record measured integer bit lengths solely as software arithmetic range checks.

Python arbitrary-precision signed integer accumulation defines Q. A private C++ helper reuses `tools/validate_p32_fma_reference.cpp` decoding and `round_positive` without editing it; it cross-checks every input encoding and every final rounded I. Before each call, assert that the exact magnitude fits the helper's unsigned integer storage. Independently validate hand literal dots (including +/-1 and 2), sign cancellation, min/max clamping and rounding ties/neighbors with Fraction arithmetic and a separately written virtual-U1 rounding implementation. Independently recompute sampled Q using Fraction products. Recompute T from raw words, compare it exactly to old validated golden integers, and recompute ordered outputs from the frozen raw encoded inputs to compare every bit with the old accuracy CSV.

This is an **ideal exact-accumulation reference**, not an implemented quire. No hardware accumulator capacity, clock, area, energy, implementation cost, or end-to-end model quality is claimed. The existing Posit arithmetic / IEEE data exchange scope is unchanged. The same one-prompt, layer-0, correlated-sample limitations as `../accuracy/protocol.md` apply. Standard provenance is [Posit Standard 2022 §4.1](https://posithub.org/docs/posit_standard-2.pdf), as documented and independently checked by the parent supplement's integer oracle; this experiment makes no assumption about a hardware quire width.

Reproduce from the repository root:

```bash
OMP_NUM_THREADS=8 MKL_NUM_THREADS=8 OPENBLAS_NUM_THREADS=8 PYTHONPATH=results/review_supplement_20261202/local/python-packages python3 results/review_supplement_20261202/quire_reference/run_reference.py > results/review_supplement_20261202/quire_reference/run.log 2>&1
```

The script writes only this new directory. The linked corrected SoftPosit archive and existing accuracy sources/data remain unchanged; private binaries and full encoded operand arrays are under ignored `local/`.
