# Packed INT8 weight control

Each output row uses a signed power-of-two exponent. For a nonzero row, choose the smallest exponent `e` such that `127 × 2^e` covers the largest absolute weight, within the signed eight-bit exponent range. Zero rows use `e = 0`. Quantize `w × 2^-e` to nearest even and clamp to `[-127, 127]`. Decode `q × 2^e` before the existing ordered FP32 fused multiply-accumulate stages. This control uses a different scale representation from the arbitrary per-row scales used by the earlier software-only INT8 control. [Quantizer](quantize.py) · [Binary32 decoder](widen_int8.svh)

Each eight-row tile begins with one 128-bit metadata beat. Its first eight bytes are two's-complement row exponents in output row order and the other eight bytes are padding. The remaining tile beats carry four groups of four INT8 weights each, ordered by reduction group, output row, and reduction term. The first beat is consumed from the same 32-beat FIFO as the weights. It is counted in traffic and elapsed cycles. The expanded control stores the identical decoded values as canonical FP32, with no per-tile metadata. Both controls use FP32 input activations and outputs. [Private build recipe](build_hw.py)

The Verilator harness measures engine cycles from accepted command through final output store. It grants eligible 128-bit beats regularly at intervals of 1 or 4 cycles and responds to each granted read after the stated 1- or 12-cycle latency. Exact FP32 output words are checked against the independent ordered software projection. Every run checks accepted matrix traffic, metadata reads, activation reads, store beats and MAC counts. Accuracy is the output L2 error relative to the original FP32 operands' binary64 dot products, divided by the reference L2 norm. The small signed-exponent control also exercises FP32 subnormal results. [Measurement driver](measure.py)

Run from this directory with the cached parent traces and oracle available.

```bash
python3 build_hw.py --jobs 5
OPENBLAS_NUM_THREADS=1 python3 measure.py --rows 32 --jobs 3 --tag tiles
OPENBLAS_NUM_THREADS=1 python3 measure.py --rows 32 --jobs 4 --mode 1 --latency 12 --tag tilesL12
OPENBLAS_NUM_THREADS=1 python3 measure.py --rows 0 --jobs 4 --mode 1 --tag full
```

The private fixture header uses little-endian words with magic `0x384d4550`, output rows, reduction length, format (`0` expanded or `3` INT8), and a zero IEEE selector. Matrix bytes follow the header, then FP32 activations and expected outputs. The per-cohort manifests retain source and fixture hashes. [Build manifest](build.json)
