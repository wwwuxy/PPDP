#include <stdint.h>

enum {
    MatrixReg = 5,
    VectorReg = 6,
    OutputReg = 7,
    CommandReg = 8,
    StatusReg = 9,
    Idle = 0x44504600,
    Running = Idle + 1,
    Done = Idle + 2,
};

static int dfpvu_gemv(const float *matrix, const float *vector, float *output,
                      unsigned rows, unsigned reduction) {
    volatile uint64_t *const registers = (volatile uint64_t *)0xd0000000;
    const uint64_t status = registers[StatusReg];
    if (status != Idle && status != Done) {
        return 1;
    }
    registers[MatrixReg] = (uintptr_t)matrix;
    registers[VectorReg] = (uintptr_t)vector;
    registers[OutputReg] = (uintptr_t)output;
    registers[CommandReg] = ((uint64_t)reduction << 32) | rows;
    uint64_t result;
    do {
        result = registers[StatusReg];
    } while (result == Running);
    return result != Done;
}
