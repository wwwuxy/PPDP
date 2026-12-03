# Cross-format arithmetic-unit observation: protocol fixed before implementation

This experiment follows the user's choice A: DFPVU remains Posit-native with
IEEE exchange. The previous `matched_fp32/` G0_FAIL and support decision are
unchanged. Nothing here establishes native FP32 arithmetic in DFPVU.

## Boundaries and ownership

DFPVU uses the frozen four-lane generated RTL
`local/verified/vsrc/PvuTop.sv`, SHA256
`be51845931df14f5d7c06d5a1d1b59cfda223ed1fa80fe386a95eaaf3758db51`, copied
byte-for-byte into this experiment's ignored `local/`. Requests set Isposit and
Outposit true, width 32, op1 ADD or op3 MUL. The original RTL is not changed.

The baseline is **FPnew32x4**, four pinned upstream `fpnew_top` scalar instances,
RV32F features, FP32-only ADDMUL PARALLEL, four distributed pipeline registers,
RNE, no vector mode, no stochastic rounding. Other operation groups are disabled.
The upstream revision and full resolved source hashes are recorded. This is an
arithmetic-unit adapter, not an Ara lane, VMFPU, processor, kernel or system.

Each external request carries a unique 32-bit tag, opcode, an active lane prefix
1..4, and four pairs of 32-bit encoded operands. Both boundaries expose one
atomic response containing four raw results, with inactive lanes zero. FPnew
ADD receives B+C and MUL receives A*B. The baseline has one registered input
slot, per-lane sent bits, and an eight-entry bounded transaction/result ring.
Each lane is sent exactly once, independently of other lanes' ready signals;
responses are collected by full tag and retire atomically in request order.
The adapter's buffering and latency count in every reported cycle. Lane
acceptance/completion pulses and flags are separately logged. A sticky adapter
error detects unmatched/duplicate lane responses.

Only `cross_format_unit/` is written. Builds and frozen RTL copies live in its
ignored `local/`; project RTL, configuration, drivers, shared reference libraries
and the old experiment remain unchanged. New testbench code uses native
Verilator and C++; no Scala functional tests are introduced.

## Input groups and independent references

1. **Common exact integers:** three fixed seeds, nonzero signed integers in
   [-127,127], plus directed prefix/tail and sign/cancellation cases. Exact
   rational decoding must prove each input and its mathematical ADD/MUL result
   is represented exactly by both P32/es2 and FP32. This is an exact-value
   domain, not a tie-free selection of approximate values. Zero results are
   allowed and checked with each format's zero semantics.
2. **Same actual FP32 snapshots:** three model profiles from
   `accuracy/local/trace-float32/`; three fixed seeds times 256 four-element
   requests per operation/profile where available. ADD uses captured lhs/rhs;
   MUL uses explicit activation/weight coordinates from captured linear tensors.
   File hashes, flat and tensor coordinates, original raw bits, encodings,
   goldens, and exclusions are preserved. Host Float/Double does not construct
   either format's inputs or goldens.

P32 encoding and arithmetic are computed from exact integers/rationals and the
Posit standard virtual (n+1)-bit U1 rounding threshold, with minpos/maxpos
saturation and NaR explicit. The independent `uint512_t` reference pattern in
`tools/validate_p32_fma_reference.cpp` is reused locally for cross-validation:
ADD=a*1+b, MUL=a*b+0. No linked software library supplies unchecked goldens.
FP32 RNE goldens use exact integer arithmetic and an independent rational/
monotone-encoding bisection cross-check. Literal anchors test ties, signs and
packing before hardware results are judged.

For each trace tuple and each format retain exact rational quantities:
original a/b and exact mathematical result T; decoded encoded inputs A/B and
their exact operation Q; decoded rounded result R. Report input errors A-a and
B-b, operation input-encoding error Q-T, arithmetic rounding error R-Q, and total
error R-T, checking the last three telescope exactly. These are local arithmetic
errors relative to the captured FP32 values, not model-quality results or
high-precision original-model truths.

## Shared event calendar and measurements

The common C++ event loop presents/holds payload after a falling edge, samples
valid/ready and response values before the next rising edge, and then advances
the clock. Source payload/valid remains stable until acceptance. Calendars keep
their external edge phase through DUT stalls: saturated; source 3 of every 4
cycles; sink ready 3 of every 5 cycles; and fixed-seed random source/sink. Output
stability, tags, opcodes, exactly-once retirement, inactive zeros and timeout are
checked. Reset edges are excluded; reset between independent streams.

Timing starts at the first logical input handshake and ends at the last output
handshake, inclusively: cycles=last-first+1. Report active elements/cycle,
first-response edge latency, per-request latency, input and sink stalls, source
gaps and output idle edges. Host I/O, encoding, references and result checking
are outside RTL cycle counts. Active work excludes tail padding. Stream length
is not RVV VL. Initial experiment limits are recorded in the manifest.

## Gates and forbidden claims

Each DUT must match its own independent bit oracle and satisfy protocol before
its scope's cycle measurements are admitted. Any failure is retained and blocks
performance claims for that scope; passing a different scope does not repair it.
Cycle observations can compare the two differently encoded units with adapter
costs stated. They must not be called bit-identical arithmetic, a passed native
FP32 G0, a full Ara speedup, an iso-resource comparison, or a frequency, power or
energy ratio. No new frequency/area/energy numbers are inferred. Fixed snapshots
do not reproduce complete inference or model task quality.
