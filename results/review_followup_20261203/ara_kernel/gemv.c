#include <riscv_vector.h>
#include <stdint.h>

#if INTEGER
#include "sp-imatmul.h"
typedef int32_t element_t;
#else
#include "sp-fmatmul.h"
typedef float element_t;
#endif

enum { Rows = 128, Reduction = 256 };
extern const element_t matrix[Rows * Reduction], vector[Reduction];
extern const uint32_t expected[Rows];
extern volatile char fake_uart;
static element_t output[Rows] __attribute__((aligned(128)));

static void put_string(const char *text) {
    for (; *text; ++text) {
        fake_uart = *text;
    }
}

static void put_unsigned(uint64_t value) {
    char digits[20];
    unsigned size = 0;
    do {
        digits[size++] = '0' + value % 10;
        value /= 10;
    } while (value);
    while (size) {
        fake_uart = digits[--size];
    }
}

static uint64_t fenced_cycle(void) {
    uint64_t cycle;
    asm volatile("fence; csrr %0, cycle" : "=r"(cycle) :: "memory");
    return cycle;
}

#if VL_CAP != 0
__attribute__((noinline)) static void gemv_reduction_axis(size_t vl) {
    for (unsigned row = 0; row < Rows; ++row) {
        const element_t *source_row = matrix + row * Reduction;
#if INTEGER
        vint32m1_t zero = __riscv_vmv_v_x_i32m1(0, vl);
        vint32m1_t sums = zero;
        for (unsigned k = 0; k < Reduction; k += vl) {
            vint32m1_t lhs = __riscv_vle32_v_i32m1(source_row + k, vl);
            vint32m1_t rhs = __riscv_vle32_v_i32m1(vector + k, vl);
            sums = __riscv_vmacc_vv_i32m1(sums, lhs, rhs, vl);
        }
        vint32m1_t reduced = __riscv_vredsum_vs_i32m1_i32m1(sums, zero, vl);
        output[row] = __riscv_vmv_x_s_i32m1_i32(reduced);
#else
        vfloat32m1_t zero = __riscv_vfmv_v_f_f32m1(0.0f, vl);
        vfloat32m1_t sums = zero;
        for (unsigned k = 0; k < Reduction; k += vl) {
            vfloat32m1_t lhs = __riscv_vle32_v_f32m1(source_row + k, vl);
            vfloat32m1_t rhs = __riscv_vle32_v_f32m1(vector + k, vl);
            sums = __riscv_vfmacc_vv_f32m1(sums, lhs, rhs, vl);
        }
        vfloat32m1_t reduced = __riscv_vfredosum_vs_f32m1_f32m1(sums, zero, vl);
        output[row] = __riscv_vfmv_f_s_f32m1_f32(reduced);
#endif
    }
}
#endif

int main(void) {
#if VL_CAP == 0
    // The M=128 upstream dispatch selects the e32,m2 eight-row kernel.
    size_t vl = __riscv_vsetvl_e32m2(1);
#else
    size_t vl = __riscv_vsetvl_e32m1(VL_CAP);
#endif
    size_t vlen_bytes;
    asm volatile("csrr %0, vlenb" : "=r"(vlen_bytes));
    if (!vl || Reduction % vl != 0) {
        put_string("Unexpected VL\n");
        return 2;
    }
    for (unsigned row = 0; row < Rows; ++row) {
        output[row] = -65536;
    }

    uint64_t start = fenced_cycle();
#if VL_CAP != 0
    gemv_reduction_axis(vl);
#elif INTEGER
    sp_imatmul(output, matrix, vector, Rows, Reduction, 1);
#else
    sp_fmatmul(output, matrix, vector, Rows, Reduction, 1);
#endif
    uint64_t cycles = fenced_cycle() - start;

    unsigned mismatches = 0;
    uint32_t checksum = 2166136261u;
    for (unsigned row = 0; row < Rows; ++row) {
        uint32_t bits;
        __builtin_memcpy(&bits, &output[row], sizeof(bits));
        mismatches += bits != expected[row];
        checksum = (checksum ^ bits) * 16777619u;
    }
    put_string("RESULT cycles=");
    put_unsigned(cycles);
    put_string(" vl=");
    put_unsigned(vl);
    put_string(" vlen_bytes=");
    put_unsigned(vlen_bytes);
    put_string(" mismatches=");
    put_unsigned(mismatches);
    put_string(" checksum=");
    put_unsigned(checksum);
    put_string("\n");
    return mismatches != 0;
}
