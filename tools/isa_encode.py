#!/usr/bin/env python3
"""Shared 16-bit ISA encoding helpers for the protocol-emulator image toolchain.

Libraries (e.g. lib_uart) and the JSON compiler both import from here so
wire recipes stay out of the compiler while encodings stay single-sourced.
"""

from __future__ import annotations


def word(op: int, a: int, b: int) -> int:
    return ((op & 0xF) << 12) | ((a & 0xF) << 8) | (b & 0xFF)


def le(w: int) -> bytes:
    return bytes((w & 0xFF, (w >> 8) & 0xFF))


def far_ld(addr: int) -> bytes:
    """LD X <- MEM[addr] (far)."""
    return le(word(0xD, 0x8, 0)) + bytes((addr & 0xFF, (addr >> 8) & 0xFF))


def far_st(addr: int) -> bytes:
    """ST MEM[addr] <- X (far)."""
    return le(word(0xD, 0x9, 0)) + bytes((addr & 0xFF, (addr >> 8) & 0xFF))


def far_jmp(op: int, target: int) -> bytes:
    """Far absolute JMP* (A[3]=1 + LIT). op: 0=JMP 1=JMP_Z 2=JMP_NZ ..."""
    return le(word(op, 0x8, 0)) + bytes((target & 0xFF, (target >> 8) & 0xFF))


def jmp_abs(from_pc: int, op: int, target: int) -> bytes:
    """Near JMP if both ends in 0x00..0xFF, else far."""
    if from_pc < 0x100 and target < 0x100:
        return le(word(op, 0, target & 0xFF))
    return far_jmp(op, target)


def emit_shift_in_bit() -> bytes:
    """Sample pin -> C, then IN_SHIFT into ISR. Preserves Y; uses OSR as temp."""
    code = bytearray()
    code += le(word(0x9, 0, 3))  # MOV X, ISR
    code += le(word(0xC, 2, 0))  # PM_GET
    code += le(word(0x9, 2, 3))  # MOV OSR, ISR
    code += le(word(0x9, 3, 0))  # MOV ISR, X
    code += le(word(0x9, 0, 2))  # MOV X, OSR
    code += le(word(0xA, 0, 0xFF))  # ADD X,0xFF -> C=(bit==1)
    code += le(word(0xB, 0x8, 0))  # IN_SHIFT 1
    return bytes(code)


# Back-compat aliases used by json_to_binary market_order emitters
_word = word
_le = le
_far_ld = far_ld
_far_st = far_st
_far_jmp = far_jmp
_jmp_abs = jmp_abs
_emit_shift_in_bit = emit_shift_in_bit
