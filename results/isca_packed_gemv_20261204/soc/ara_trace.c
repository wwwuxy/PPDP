#include <stddef.h>
#include <stdint.h>

extern const float matrix[M * K], vector[K];
extern volatile char fake_uart;
static float output[M] __attribute__((aligned(128)));

#include "rvv_kernel.h"

static void put_string(const char *text) {
    for (; *text; ++text) fake_uart = *text;
}

static void print_word(uint64_t word) {
    const char digits[] = "0123456789abcdef";
    for (int nibble = 15; nibble >= 0; --nibble)
        fake_uart = digits[(word >> (4 * nibble)) & 15];
}

static inline uint64_t fenced_cycle(void) {
    uint64_t cycle;
    asm volatile("fence iorw, iorw; csrr %0, cycle" : "=r"(cycle) :: "memory");
    return cycle;
}

int main(void) {
    const uint64_t start = fenced_cycle();
    const size_t active = project(matrix, vector, output);
    const uint64_t cycles = fenced_cycle() - start;
    if (active != VECTOR_LENGTH) return 3;
    put_string("ARA cycles=");
    print_word(cycles);
    put_string(" output=");
    for (unsigned i = 0; i < M; ++i) {
        uint32_t bits;
        __builtin_memcpy(&bits, &output[i], sizeof(bits));
        print_word(bits);
    }
    put_string("\n");
    return 0;
}
