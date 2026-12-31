#!/usr/bin/env python3
"""SPI wire library — reusable ISA programs for SPI mode-0 slave.

Separate from the JSON compiler. Protocol JSON invokes an entry; the compiler
only links the returned engine blobs into a Loader image.

Invoke from JSON with either:

  "use_library": { "name": "spi", "entry": "slave_echo_byte" }

or a namespaced behaviour action:

  "default_action": "spi.slave_echo_byte"

Pin map (pin_manager CH5 composite; image binds E0 to P=5)
---------------------------------------------------------
  ui_in[6]  CS_n  (active low)
  ui_in[5]  SCLK  (mode 0: idle low)
  ui_in[4]  MOSI
  uo_out[6] MISO

CH5 GET packing: {5'b0, CS_n, SCLK, MOSI}
CH5 PUT drives MISO from OSR[0].

Bit timing uses GET+AND+JMP polls. Accumulator lives in X (not ISR) because
PM_GET overwrites ISR on every poll.

Entries
-------
slave_echo_byte
    E0 (CH5): first CS frame captures one MSB-first byte to mailbox;
    second CS frame shifts that byte out on MISO (mode 0).
    E1–E3: HALT.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from isa_encode import far_jmp, far_ld, far_st, jmp_abs, le, word

DEFAULT_FLAG_ADDR = 0x3C4
DEFAULT_DATA_ADDR = 0x3C5
DEFAULT_CODE_BASE = 0x40

MASK_MOSI = 0x01
MASK_SCLK = 0x02
MASK_CS = 0x04

HALT_LE = bytes((0x00, 0x70))


@dataclass
class EngineProgram:
    """Linked multi-engine program produced by a library entry."""

    code: list[bytes]
    channel_p: tuple[int, ...]
    code_base: int
    flag_addr: int
    data_addr: int
    flavor: str
    labels: list[str]
    notes: list[str] = field(default_factory=list)

    @property
    def n_engines(self) -> int:
        return len(self.code)


def pm_get() -> bytes:
    return le(word(0xC, 2, 0))


def pm_put() -> bytes:
    return le(word(0xC, 3, 0))


def put_miso(bit: int) -> bytes:
    """SET X,bit; MOV OSR,X; PM_PUT — drive MISO immediately."""
    return le(word(0x8, 0, bit & 1)) + le(word(0x9, 2, 0)) + pm_put()


def poll_mask_zero(pc: int, mask: int) -> bytes:
    """Spin until (GET & mask) == 0. Clobbers ISR/X."""
    code = bytearray()
    loop = pc
    code += pm_get()
    code += le(word(0x9, 0, 3))  # MOV X, ISR
    code += le(word(0xA, 0x2, mask))  # AND X, mask
    code += jmp_abs(pc + len(code), 2, loop)  # JMP_NZ
    return bytes(code)


def poll_mask_nonzero(pc: int, mask: int) -> bytes:
    """Spin until (GET & mask) != 0. Clobbers ISR/X."""
    code = bytearray()
    loop = pc
    code += pm_get()
    code += le(word(0x9, 0, 3))
    code += le(word(0xA, 0x2, mask))
    code += jmp_abs(pc + len(code), 1, loop)  # JMP_Z
    return bytes(code)


def _shl1_osr_to_x() -> bytes:
    """X = OSR << 1. Uses ISR+IN_SHIFT; clears C first. ALU has no reg/reg ADD."""
    code = bytearray()
    code += le(word(0x8, 0, 0))  # SET X, 0
    code += le(word(0xA, 0, 0))  # ADD X, 0 → C=0
    code += le(word(0x9, 3, 2))  # MOV ISR, OSR
    code += le(word(0xB, 0x8, 0))  # IN_SHIFT 1 → ISR=(OSR<<1)|0
    code += le(word(0x9, 0, 3))  # MOV X, ISR
    return bytes(code)


def rx_shift_in_mosi(pc: int) -> bytes:
    """After SCLK-high poll: X = (OSR<<1)|mosi. OSR holds accum across polls."""
    code = bytearray()
    start = pc
    code += pm_get()
    code += le(word(0x9, 0, 3))  # MOV X, ISR (sample)
    code += le(word(0xA, 0x2, MASK_MOSI))  # X = mosi; Z=(!mosi)
    jmp_z = len(code)
    code += far_jmp(1, 0)  # JMP_Z → mosi0
    code += _shl1_osr_to_x()
    code += le(word(0xA, 0, 1))  # ADD X, 1
    jmp_done = len(code)
    code += far_jmp(0, 0)
    mosi0 = start + len(code)
    code[jmp_z : jmp_z + 4] = far_jmp(1, mosi0)
    code += _shl1_osr_to_x()
    done = start + len(code)
    code[jmp_done : jmp_done + 4] = far_jmp(0, done)
    return bytes(code)


def program_slave_echo_byte(pc: int, flag_addr: int, data_addr: int) -> bytes:
    code = bytearray()
    start = pc

    code += put_miso(0)

    rx_cs = start + len(code)
    code += poll_mask_zero(rx_cs, MASK_CS)

    code += le(word(0x8, 0, 0))  # accum X=0
    code += le(word(0x8, 1, 8))  # Y=8
    bit_rx = start + len(code)
    code += le(word(0x9, 2, 0))  # MOV OSR, X  (save accum)
    wait_hi = start + len(code)
    code += poll_mask_nonzero(wait_hi, MASK_SCLK)
    shift_pc = start + len(code)
    frag = rx_shift_in_mosi(shift_pc)
    code += frag  # X = updated accum
    code += le(word(0x9, 2, 0))  # MOV OSR, X  (save before wait_lo poll)
    wait_lo = start + len(code)
    code += poll_mask_zero(wait_lo, MASK_SCLK)
    code += le(word(0x9, 0, 2))  # MOV X, OSR  (restore accum)
    code += le(word(0xA, 0x5, 1))  # SUB Y, 1
    code += jmp_abs(start + len(code), 2, bit_rx)

    code += far_st(data_addr)  # ST accum X
    code += le(word(0x8, 0, 1))
    code += far_st(flag_addr)

    gap = start + len(code)
    code += poll_mask_nonzero(gap, MASK_CS)

    # -------- TX frame --------
    tx_cs = start + len(code)
    code += poll_mask_zero(tx_cs, MASK_CS)
    code += far_ld(data_addr)
    code += le(word(0x9, 1, 0))  # MOV Y, X  (byte in Y; X free for masks)

    for mask in (0x80, 0x40, 0x20, 0x10, 0x08, 0x04, 0x02, 0x01):
        code += le(word(0x9, 0, 1))  # MOV X, Y
        code += le(word(0xA, 0x2, mask))
        code += le(word(0xA, 0, 0))  # Z=(bit clear)
        jmp_z = len(code)
        code += far_jmp(1, 0)
        code += put_miso(1)
        jmp_clks = len(code)
        code += far_jmp(0, 0)
        drive0 = start + len(code)
        code[jmp_z : jmp_z + 4] = far_jmp(1, drive0)
        code += put_miso(0)
        clks = start + len(code)
        code[jmp_clks : jmp_clks + 4] = far_jmp(0, clks)
        low = start + len(code)
        code += poll_mask_zero(low, MASK_SCLK)
        hi = start + len(code)
        code += poll_mask_nonzero(hi, MASK_SCLK)

    code += put_miso(0)
    done_cs = start + len(code)
    code += poll_mask_nonzero(done_cs, MASK_CS)
    code += le(word(0x8, 0, 0))
    code += far_st(flag_addr)
    code += far_jmp(0, start)
    return bytes(code)


def build_slave_echo_byte(
    *,
    code_base: int = DEFAULT_CODE_BASE,
    flag_addr: int = DEFAULT_FLAG_ADDR,
    data_addr: int = DEFAULT_DATA_ADDR,
) -> EngineProgram:
    e0_pc = code_base
    e0 = program_slave_echo_byte(e0_pc, flag_addr, data_addr)
    e1_pc = (e0_pc + len(e0) + 1) & ~1
    e1 = HALT_LE
    e2_pc = (e1_pc + len(e1) + 1) & ~1
    e2 = HALT_LE
    e3_pc = (e2_pc + len(e2) + 1) & ~1
    e3 = HALT_LE

    return EngineProgram(
        code=[e0, e1, e2, e3],
        channel_p=(5, 5, 5, 5),
        code_base=code_base,
        flag_addr=flag_addr,
        data_addr=data_addr,
        flavor="spi.slave_echo_byte",
        labels=["SPI_SLAVE_ECHO", "HALT", "HALT", "HALT"],
        notes=[
            "lib_spi.slave_echo_byte: E0 CH5 mode-0 RX frame → mailbox → TX frame MISO",
            "pins: CS=ui[6] SCLK=ui[5] MOSI=ui[4] MISO=uo[6]",
            "accum in X/OSR — PM_GET polls must not use ISR as accum",
            f"mailbox flag={flag_addr:#x} data={data_addr:#x}",
        ],
    )


def layout_pcs(prog: EngineProgram) -> list[int]:
    pcs = []
    pc = prog.code_base
    for blob in prog.code:
        pcs.append(pc)
        pc = (pc + len(blob) + 1) & ~1
    return pcs


ENTRIES = {
    "slave_echo_byte": build_slave_echo_byte,
}


def resolve(entry: str, **kwargs) -> EngineProgram:
    key = entry.strip().lower()
    if key.startswith("spi."):
        key = key.split(".", 1)[1]
    if key not in ENTRIES:
        known = ", ".join(sorted(ENTRIES))
        raise KeyError(f"lib_spi: unknown entry {entry!r} (known: {known})")
    return ENTRIES[key](**kwargs)
