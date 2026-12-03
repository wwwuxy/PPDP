# Existing MAX_VECTOR_SIZE boundary probe

This experiment measures the current source with only the existing elaboration constant changed in isolated copies. It introduces no ports, opcode meanings, format conversions, lane semantics, or source fixes. Arithmetic is Posit32/es2 with Posit inputs and outputs. IEEE input/output arithmetic and performance are outside this probe.

## Reproduce

From the DFPVU repository root:

```sh
python3 results/review_supplement_20261202/lane_probe/run_probe.py --lanes 16 --emission-mode all --jobs 2 --stage-timeout-seconds 900
python3 results/review_supplement_20261202/lane_probe/finalize_report.py --emission-mode all
```

The first command returns 1 if any elaboration, build, or behavior probe fails. This is expected when reproducing the recorded counterexamples. The second verifies the source-copy delta, complete retirements, tags/opcodes, and every expected/actual pair, retaining failed arithmetic outcomes. A verifier success means evidence consistency, not arithmetic success.

Each elaboration/build/behavior stage has a 900-second limit. A timeout remains a timeout, with no inference that elaboration or arithmetic succeeded. This separately labelled all-mode attempt uses the runner's built-in limit with an isolated subprocess group and PID/start-time validation. Its manifest and stage logs retain any timeout, normalized timeout status, and actual process exit code.

Each copy contains the full `src/` tree including `src/main/resources/`, `build.sbt`, `project/build.properties`, `makefile`, `.config`, and `clean_line.py`. The only source edit is `MAX_VECTOR_SIZE = 1/2/4/8/16` in the copied `Elaborate.scala`. `make verilog` invokes sbt solely for compilation/elaboration; no Scala tests are run. The existing `DFPVU_PRESERVE_AGGREGATE=all` emission setting preserves internal aggregates while keeping the observed top-level Verilator ports. This changes representation of the generated RTL, not interface or arithmetic semantics.

All writable sbt tools/caches, source copies, emitted RTL, drivers, and object directories reside under `lane_probe/local/`. `CHISEL_FIRTOOL_PATH` points to the existing shared `local/bin/` directory; its firtool wrapper invokes the existing x86 binary through QEMU. The shared reference libraries are not linked or rebuilt. `manifest-all.json` records command arrays, working directories, environment settings, exit codes, elapsed times, and SHA-256 hashes; `logs/` retains full stdout/stderr. `audit-all.json` records tool versions and verifies each copy's source delta and full resource closure. The root source/config hashes before and after the run are compared explicitly.

## Exact input and oracle

Every physical lane receives raw P32/es2 `1 = 0x40000000` in both multiplicands. Opcode 5 Dot starts at zero; opcode 11 ordered FMA starts at raw P32 `1`, making the expected exact integer `active_prefix` and `active_prefix + 1`, respectively. All expected integers 1 through 32 are derived by an independent Python `Fraction` decoder and monotonic bisection over positive finite P32 encodings. No host Float/Double conversion, SoftPosit, or DUT decoder result constructs the expected values. Exact decoding confirms `0x40000000=1`, `0x48000000=2`, `0x50000000=4`, `0x58000000=8`, and `0x60000000=16`; the complete mapping is recorded in the manifest. These exact small integer sums require no rounding assumption.

Each case is one outstanding ready/valid transaction. The source holds all operand/control bits and valid until acceptance; the sink stays ready. Requests and responses are sampled before the rising edge, with two initial reset edges excluded. Tag and returned opcode must match. Each request has a 1000-edge timeout. CSV files record acceptance/retirement edges and raw expected/actual P32 scalar results. The exact behavior is directed screening; this does not claim random arithmetic coverage, throughput, timing closure, or physical scaling.

## Existing vector_size encodability

The unchanged request and top-level `vector_size` fields are 3-bit UInt. Literal 0 selects the elaborated maximum; encodings 1 through 7 select those active prefixes when within the elaborated limit. The probe uses no out-of-range selector. MAX_VECTOR_SIZE 8 therefore exposes prefixes 1..7 and 8 via 0. MAX_VECTOR_SIZE 16 exposes prefixes 1..7 and 16 via 0; intermediate prefixes 8..15 cannot be requested through this interface. The emitted control width is recorded for every successful elaboration. Prefix 0 is not an empty vector under the existing semantics.

## Actual results

| MAX_VECTOR_SIZE | make verilog exit | Verilator build exit | Directed arithmetic results |
|---:|---:|---:|---|
| 16 | 124 | not run | ELABORATION_TIMEOUT |

`actual-all.json` contains every decoded and raw expected/actual result; each `local/lanes-16-all/actual.csv` retains the simulator record.


The none-mode 1/2/4-lane directed cases are recorded in protocol.md; this separate all-mode attempt measures sixteen lanes only. They do not establish all-format or all-operation parameter support. The 16-lane interface cannot express 8..15 active prefixes; that encodability boundary remains unchanged and no new semantics are proposed.

This is a separately labelled follow-up using the existing aggregate-all option after aggregate-none reached its 900-second elaboration limit. The original none-mode timeout and logs remain in manifest.json and logs/lanes-16-elaborate.txt.
