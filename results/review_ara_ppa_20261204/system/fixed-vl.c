/* Included in the generated benchmark with ROWS, REDUCTION and LMUL. */
#define STR_(x) #x
#define STR(x) STR_(x)
__attribute__((noinline))
static void gemv_fixed_vl(const float *a, const float *x, float *y, size_t vl) {
    const float *end = a + Rows * Reduction;
    /* v0 and v1 hold scalar reduction values; all vector groups are aligned.
     * Switch VL once, keep x in the VRF, and move the reduction to a scalar store. */
    asm volatile(
        "vsetvli zero,%[vl],e32,m" STR(LMUL) ",ta,ma\n\t"
        "vmv.v.i v0,0\n\t"
        "vle32.v v8,(%[x])\n\t"
#if LMUL == 1 && REDUCTION >= 256
        "addi t0,%[x],512\n\tvle32.v v9,(t0)\n\t"
#endif
#if LMUL == 1 && REDUCTION == 1024
        "addi t0,t0,512\n\tvle32.v v10,(t0)\n\t"
        "addi t0,t0,512\n\tvle32.v v11,(t0)\n\t"
        "addi t0,t0,512\n\tvle32.v v12,(t0)\n\t"
        "addi t0,t0,512\n\tvle32.v v13,(t0)\n\t"
        "addi t0,t0,512\n\tvle32.v v14,(t0)\n\t"
        "addi t0,t0,512\n\tvle32.v v15,(t0)\n\t"
#endif
        "1:\n\t"
        "vle32.v v16,(%[a])\n\t"
        "vfmul.vv v24,v16,v8\n\t"
#if LMUL == 1 && REDUCTION >= 256
        "addi t0,%[a],512\n\tvle32.v v16,(t0)\n\tvfmacc.vv v24,v16,v9\n\t"
#endif
#if LMUL == 1 && REDUCTION == 1024
        "addi t0,t0,512\n\tvle32.v v16,(t0)\n\tvfmacc.vv v24,v16,v10\n\t"
        "addi t0,t0,512\n\tvle32.v v16,(t0)\n\tvfmacc.vv v24,v16,v11\n\t"
        "addi t0,t0,512\n\tvle32.v v16,(t0)\n\tvfmacc.vv v24,v16,v12\n\t"
        "addi t0,t0,512\n\tvle32.v v16,(t0)\n\tvfmacc.vv v24,v16,v13\n\t"
        "addi t0,t0,512\n\tvle32.v v16,(t0)\n\tvfmacc.vv v24,v16,v14\n\t"
        "addi t0,t0,512\n\tvle32.v v16,(t0)\n\tvfmacc.vv v24,v16,v15\n\t"
#endif
#if ALIGNED_REDUCTION
        // This Ara revision applies general LMUL register alignment checks
        // even to the scalar result and seed of a reduction.
        "vmv.v.i v0,0\n\t"
        "vfredusum.vs v0,v24,v0\n\t"
        "vfmv.f.s ft0,v0\n\t"
#else
        "vfredusum.vs v1,v24,v0\n\t"
        "vfmv.f.s ft0,v1\n\t"
#endif
        "fsw ft0,0(%[y])\n\t"
        "add %[a],%[a],%[stride]\n\t"
        "addi %[y],%[y],4\n\t"
        "bne %[a],%[end],1b"
        : [a] "+&r"(a), [y] "+&r"(y)
        : [x] "r"(x), [end] "r"(end), [vl] "r"(vl), [stride] "r"((size_t)Reduction * 4)
        : "ft0", "t0", "memory", "v0", "v1",
          "v8", "v9", "v10", "v11", "v12", "v13", "v14", "v15",
          "v16", "v17", "v18", "v19", "v20", "v21", "v22", "v23",
          "v24", "v25", "v26", "v27", "v28", "v29", "v30", "v31");
}
