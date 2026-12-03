#!/usr/bin/env python3
"""Disassemble a linked RV64 ELF with the system LLVM C API."""

import ctypes as c
import ctypes.util
import re
import subprocess
from pathlib import Path


def disassemble(elf, readelf, library):
    headers = subprocess.check_output([readelf, "-W", "-S", "-s", str(elf)], text=True)
    text = re.search(r"\[\s*(\d+)\]\s+\.text\s+PROGBITS\s+([0-9a-f]+)\s+([0-9a-f]+)\s+([0-9a-f]+)", headers)
    assert text, f"No .text section in {elf}"
    section, address, offset, size = text.groups()
    address, offset, size = [int(value, 16) for value in (address, offset, size)]
    names = {}
    for match in re.finditer(r"^\s+\d+:\s+([0-9a-f]+)\s+\d+\s+\S+\s+\S+\s+\S+\s+" + section + r"\s+(\S+)\s*$", headers, re.M):
        slot, name = match.groups()
        if not name.startswith("$"):
            names.setdefault(int(slot, 16), []).append(name)

    llvm = c.CDLL(library)
    llvm.LLVMInitializeRISCVTargetInfo()
    llvm.LLVMInitializeRISCVTargetMC()
    llvm.LLVMInitializeRISCVDisassembler()
    llvm.LLVMCreateDisasmCPUFeatures.restype = c.c_void_p
    llvm.LLVMCreateDisasmCPUFeatures.argtypes = [c.c_char_p, c.c_char_p, c.c_char_p, c.c_void_p,
                                                  c.c_int, c.c_void_p, c.c_void_p]
    llvm.LLVMDisasmInstruction.restype = c.c_size_t
    llvm.LLVMDisasmInstruction.argtypes = [c.c_void_p, c.c_char_p, c.c_uint64, c.c_uint64,
                                            c.c_char_p, c.c_size_t]
    llvm.LLVMDisasmDispose.argtypes = [c.c_void_p]
    context = llvm.LLVMCreateDisasmCPUFeatures(b"riscv64-unknown-elf", b"generic-rv64",
                                              b"+m,+a,+f,+d,+c,+v", None, 0, None, None)
    assert context
    output = c.create_string_buffer(512)
    data = elf.read_bytes()[offset:offset + size]
    try:
        lines = []
        instructions = []
        position = 0
        while position < len(data):
            pc = address + position
            if pc in names:
                lines.extend(f"\n{pc:016x} <{name}>:" for name in names[pc])
            window = data[position:position + 4]
            advance = llvm.LLVMDisasmInstruction(context, window, len(window), pc, output, len(output))
            if advance:
                instruction = output.value.decode().strip()
                instructions.append(instruction)
            else:
                advance = 4 if window[0] & 3 == 3 else 2
                instruction = "<undecoded>"
            lines.append(f"  {pc:08x}: {window[:advance].hex():8}  {instruction}")
            position += advance
        return "\n".join(lines) + "\n", instructions
    finally:
        llvm.LLVMDisasmDispose(context)
