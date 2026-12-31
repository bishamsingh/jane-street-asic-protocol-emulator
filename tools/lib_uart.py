#!/usr/bin/env python3
"""UART wire library — reusable ISA programs for UART-ish framing.

Separate from the JSON compiler. Protocol JSON invokes an entry; the compiler
only links the returned engine blobs into a Loader image.

Invoke from JSON with either:

  "use_library": { "name": "uart", "entry": "echo_on_tx" }

or a namespaced behaviour action:

  "default_action": "uart.echo_on_tx"

Entries
-------
echo_on_tx
    E0: edge-assemble one RX byte into a mailbox, wait for TX drain.
    E3: poll mailbox, PM_TICK TX the byte MSB-first, clear flag.
    E1: far-LD hammer (keeps E0 sample stretch stable while E3 TXes).
    E2: HALT.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from isa_encode import emit_shift_in_bit, far_jmp, far_ld, far_st, jmp_abs, le, word

# Default echo mailbox (matches MARKET_ORDER_MAP ack slot; LOAD zeros it).
DEFAULT_FLAG_ADDR = 0x3C4
DEFAULT_DATA_ADDR = 0x3C5
DEFAULT_CODE_BASE = 0x40

HALT_LE = bytes((0x00, 0x70))


@dataclass
class EngineProgram:
    """Linked multi-engine program produced by a library entry."""

    code: list[bytes]  # one blob per engine (index = engine id)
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


def put_level_tick(bit: int) -> bytes:
    """SET X,bit; MOV OSR,X; PM_PUT; PM_TICK — level held for one full bit_tick."""
    return (
        le(word(0x8, 0, bit & 1))
        + le(word(0x9, 2, 0))
        + le(word(0xC, 3, 0))
        + le(word(0xC, 4, 4))
    )


def tx_byte_msb_from_mem(pc: int, data_addr: int) -> tuple[bytes, int]:
    """UART-ish TX: start(0)x2, 8 data MSB-first, stop(1). PM_TICK paced.

    Align to bit_tick first so every bit is a full period. Byte loaded into Y.
    """
    code = bytearray()
    start = pc
    code += far_ld(data_addr)
    code += le(word(0x9, 1, 0))  # MOV Y, X
    code += le(word(0xC, 4, 4))  # align
    code += put_level_tick(0)
    code += put_level_tick(0)
    for mask in (0x80, 0x40, 0x20, 0x10, 0x08, 0x04, 0x02, 0x01):
        code += le(word(0x9, 0, 1))
        code += le(word(0xA, 0x2, mask))
        jmp_z = len(code)
        code += far_jmp(1, 0)
        code += put_level_tick(1)
        jmp_next = len(code)
        code += far_jmp(0, 0)
        put0 = start + len(code)
        code[jmp_z : jmp_z + 4] = far_jmp(1, put0)
        code += put_level_tick(0)
        next_bit = start + len(code)
        code[jmp_next : jmp_next + 4] = far_jmp(0, next_bit)
    code += put_level_tick(1)
    return bytes(code), start + len(code)


def assemble_byte_edge(pc: int, stretch_addrs: tuple[int, int]) -> tuple[bytes, int]:
    """Edge RX: align + far-LD stretch + 8x(TICK, sample) into ISR.

    Host start x2. Far LDs stretch into the first data bit without a full skip.
    """
    code = bytearray()
    start = pc
    code += le(word(0x8, 3, 0))  # SET ISR, 0
    code += le(word(0x8, 1, 8))  # SET Y, 8
    wait = start + len(code)
    code += le(word(0xC, 2, 0))  # PM_GET
    code += le(word(0x9, 0, 3))
    code += le(word(0xA, 0, 0))
    code += jmp_abs(start + len(code), 2, wait)
    code += le(word(0xC, 4, 4))  # align
    code += far_ld(stretch_addrs[0])
    code += far_ld(stretch_addrs[1])
    bit_loop = start + len(code)
    code += le(word(0xC, 4, 4))
    code += emit_shift_in_bit()
    code += le(word(0xA, 0x5, 1))
    code += jmp_abs(start + len(code), 2, bit_loop)
    return bytes(code), start + len(code)


def program_rx_to_mailbox(pc: int, flag_addr: int, data_addr: int) -> bytes:
    """Assemble one UART byte -> mailbox; wait for peer to clear flag; loop."""
    code = bytearray()
    start = pc
    asm, _ = assemble_byte_edge(start, (data_addr, flag_addr))
    code += asm
    code += le(word(0x9, 0, 3))  # MOV X, ISR
    code += far_st(data_addr)
    code += le(word(0x8, 0, 1))
    code += far_st(flag_addr)
    wait = start + len(code)
    code += far_ld(flag_addr)
    code += le(word(0xA, 0, 0))
    code += jmp_abs(start + len(code), 2, wait)
    code += jmp_abs(start + len(code), 0, start)
    return bytes(code)


def program_tx_from_mailbox(pc: int, flag_addr: int, data_addr: int) -> bytes:
    """Idle-high TX; poll flag; PM_TICK-paced MSB TX; clear flag; loop."""
    code = bytearray()
    start = pc
    code += le(word(0x8, 0, 1))
    code += le(word(0x9, 2, 0))
    code += le(word(0xC, 3, 0))  # PM_PUT idle high
    poll = start + len(code)
    code += far_ld(data_addr)
    code += far_ld(flag_addr)
    code += le(word(0xA, 0, 0))
    jmp_nz = len(code)
    code += far_jmp(2, 0)
    code += far_jmp(0, poll)
    send = start + len(code)
    code[jmp_nz : jmp_nz + 4] = far_jmp(2, send)
    tx_body, _ = tx_byte_msb_from_mem(send, data_addr)
    code += tx_body
    code += le(word(0x8, 0, 0))
    code += far_st(flag_addr)
    code += far_jmp(0, poll)
    return bytes(code)


def program_ld_hammer(pc: int, addrs: tuple[int, int]) -> bytes:
    """Continuous far-LD traffic so edge-sample stretch stays stable during TX."""
    code = bytearray()
    start = pc
    loop = start
    code += far_ld(addrs[0])
    code += far_ld(addrs[1])
    code += far_jmp(0, loop)
    return bytes(code)


def build_echo_on_tx(
    *,
    code_base: int = DEFAULT_CODE_BASE,
    flag_addr: int = DEFAULT_FLAG_ADDR,
    data_addr: int = DEFAULT_DATA_ADDR,
) -> EngineProgram:
    """Full echo program: RX byte on CH0, TX same byte on CH1."""
    e0_pc = code_base
    e0 = program_rx_to_mailbox(e0_pc, flag_addr, data_addr)
    e3_pc = (e0_pc + len(e0) + 1) & ~1
    e3 = program_tx_from_mailbox(e3_pc, flag_addr, data_addr)
    e1_pc = (e3_pc + len(e3) + 1) & ~1
    e1 = program_ld_hammer(e1_pc, (data_addr, flag_addr))
    e2_pc = (e1_pc + len(e1) + 1) & ~1
    e2 = HALT_LE

    # Pack as engine-indexed list; placement uses sequential PCs from labels.
    # Linker places by walking laid-out offsets stored implicitly in blob order
    # via place_echo_layout below — return explicit layout in notes + attrs.
    return EngineProgram(
        code=[e0, e1, e2, e3],
        channel_p=(0, 0, 0, 1),
        code_base=code_base,
        flag_addr=flag_addr,
        data_addr=data_addr,
        flavor="uart.echo_on_tx",
        labels=["UART_ECHO_RX", "LD_HAMMER", "HALT", "UART_ECHO_TX"],
        notes=[
            "lib_uart.echo_on_tx: E0 RX -> mailbox; E3 TX same byte MSB-first",
            "E1 continuous far-LD hammer keeps E0 sample phase stable",
            f"mailbox flag={flag_addr:#x} data={data_addr:#x}",
        ],
    )


def layout_echo_pcs(prog: EngineProgram) -> list[int]:
    """Entry PCs for echo_on_tx layout (E0, E1, E2, E3) matching build order."""
    e0_pc = prog.code_base
    e0, e1, e2, e3 = prog.code[0], prog.code[1], prog.code[2], prog.code[3]
    # Rebuild was E0, E3, E1, E2 in address order — match program_rx builder.
    # EngineProgram.code is indexed by engine id; address order differs.
    e3_pc = (e0_pc + len(e0) + 1) & ~1
    e1_pc = (e3_pc + len(e3) + 1) & ~1
    e2_pc = (e1_pc + len(e1) + 1) & ~1
    return [e0_pc, e1_pc, e2_pc, e3_pc]


ENTRIES = {
    "echo_on_tx": build_echo_on_tx,
}


def resolve(entry: str, **kwargs) -> EngineProgram:
    key = entry.strip().lower()
    if key.startswith("uart."):
        key = key.split(".", 1)[1]
    if key not in ENTRIES:
        known = ", ".join(sorted(ENTRIES))
        raise KeyError(f"lib_uart: unknown entry {entry!r} (known: {known})")
    return ENTRIES[key](**kwargs)
