#include <stdint.h>

enum {
    MatrixReg = 5, VectorReg, OutputReg, CommandReg, StatusReg,
    TrafficReg, CyclesReg, EventsReg,
    Idle = 0x50474d00, Running, Done, Fault,
};

extern const unsigned char matrix[];
extern const uint32_t vector[K], expected[M];
extern volatile char fake_uart;
static volatile uint32_t output[M] __attribute__((aligned(128)));

static void put_string(const char *text) {
    for (; *text; ++text) fake_uart = *text;
}

static void put_unsigned(uint64_t value) {
    char digits[20];
    unsigned size = 0;
    do {
        digits[size++] = '0' + value % 10;
        value /= 10;
    } while (value);
    while (size) fake_uart = digits[--size];
}

static uint64_t fenced_cycle(void) {
    uint64_t cycle;
    asm volatile("fence iorw, iorw; csrr %0, cycle" : "=r"(cycle) :: "memory");
    return cycle;
}

int main(void) {
    volatile uint64_t *const registers = (volatile uint64_t *)0xd0000000;
    const uint64_t idle = registers[StatusReg];
    if (idle != Idle) {
        put_string("INTERFACE status=");
        put_unsigned(idle);
        put_string("\n");
        return 2;
    }

    const uint64_t start = fenced_cycle();
    registers[MatrixReg] = (uintptr_t)matrix;
    registers[VectorReg] = (uintptr_t)vector;
    registers[OutputReg] = (uintptr_t)output;
    asm volatile("fence iorw, iorw" ::: "memory");
    registers[CommandReg] = ((uint64_t)K << 32) | (STREAMING << 19) |
                            (POSIT << 18) | (FORMAT << 16) | M;
    uint64_t status;
    do {
        status = registers[StatusReg];
    } while (status == Idle || status == Running);
    const uint64_t cycles = fenced_cycle() - start;
    if (status != Done) {
        put_string("COMMAND status=");
        put_unsigned(status);
        put_string("\n");
        return 3;
    }

    const uint64_t traffic = registers[TrafficReg];
    const uint64_t engine_cycles = registers[CyclesReg];
    const uint64_t events = registers[EventsReg];
    const unsigned vector_beats = traffic & 0xfffff;
    const unsigned weight_beats = (traffic >> 20) & 0xfffff;
    const unsigned output_beats = (traffic >> 40) & 0xfffff;
    const unsigned mac_events = (uint32_t)events;
    const unsigned exchange_events = events >> 32;
    unsigned mismatches = 0;
    uint32_t checksum = 2166136261u;
    for (unsigned row = 0; row < M; ++row) {
        const uint32_t bits = output[row];
        mismatches += bits != expected[row];
        checksum = (checksum ^ bits) * 16777619u;
    }
    put_string("RESULT cycles=");
    put_unsigned(cycles);
    put_string(" engine_cycles=");
    put_unsigned(engine_cycles);
    put_string(" vector_beats=");
    put_unsigned(vector_beats);
    put_string(" weight_beats=");
    put_unsigned(weight_beats);
    put_string(" output_beats=");
    put_unsigned(output_beats);
    put_string(" mac_events=");
    put_unsigned(mac_events);
    put_string(" exchange_events=");
    put_unsigned(exchange_events);
    put_string(" mismatches=");
    put_unsigned(mismatches);
    put_string(" checksum=");
    put_unsigned(checksum);
    put_string("\n");
    return mismatches != 0 || vector_beats != K / 4 || output_beats != M / 4 ||
           weight_beats != M * K / (FORMAT == 0 ? 4 : 8) || mac_events != M * K / 4 ||
           exchange_events != (POSIT ? (K + M) / 4 : 0);
}
