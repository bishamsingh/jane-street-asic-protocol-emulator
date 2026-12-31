#!/usr/bin/env python3
"""UART debug log library — text on TX lives entirely in the loaded .bin.

RTL stays generic. JSON names a log engine (default E3 / CH1) and a message;
this library emits bit-bang UART puts into that engine's code.

  "use_library": { "name": "log", "entry": "uart_banner", "message": "ready" }
  "log_engine": "E3"
  "log": "fallback message if use_library.message omitted"

Entries
-------
uart_banner
    Named engine TX's the message once (8N1 MSB-first, idle-high), then HALTs.
    Other engines HALT. Channel P=1 (UART TX) on the log engine only.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from isa_encode import far_jmp, le, word
from lib_uart import put_level_tick

DEFAULT_FLAG_ADDR = 0x3C4
DEFAULT_DATA_ADDR = 0x3C5
DEFAULT_CODE_BASE = 0x40
DEFAULT_LOG_ENGINE = 3

HALT_LE = bytes((0x00, 0x70))


@dataclass
class EngineProgram:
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


def tx_byte_imm(pc: int, value: int) -> bytes:
    """Start + 8 data MSB-first + stop; byte in Y via SET Y,imm."""
    code = bytearray()
    start = pc
    code += le(word(0x8, 1, value & 0xFF))  # SET Y, byte
    code += le(word(0xC, 4, 4))  # align bit_tick
    code += put_level_tick(0)
    code += put_level_tick(0)
    for mask in (0x80, 0x40, 0x20, 0x10, 0x08, 0x04, 0x02, 0x01):
        code += le(word(0x9, 0, 1))  # MOV X, Y
        code += le(word(0xA, 0x2, mask))
        jmp_z = len(code)
        code += far_jmp(1, 0)
        code += put_level_tick(1)
        jmp_next = len(code)
        code += far_jmp(0, 0)
        put0 = start + len(code)
        code[jmp_z : jmp_z + 4] = far_jmp(1, put0)
        code += put_level_tick(0)
        nxt = start + len(code)
        code[jmp_next : jmp_next + 4] = far_jmp(0, nxt)
    code += put_level_tick(1)  # stop
    return bytes(code)


def program_uart_banner(pc: int, message: str) -> bytes:
    """Idle-high, TX message, short gap, repeat (so hosts can sync anytime)."""
    text = message.encode("ascii", errors="replace")
    if not text.endswith(b"\n"):
        text += b"\n"
    if len(text) > 80:
        raise ValueError(f"lib_log: message too long ({len(text)} > 80)")

    code = bytearray()
    start = pc
    # Idle high + a few bit times before first start bit
    code += le(word(0x8, 0, 1))
    code += le(word(0x9, 2, 0))
    code += le(word(0xC, 3, 0))
    for _ in range(4):
        code += le(word(0xC, 4, 4))  # PM_TICK
    for b in text:
        frag = tx_byte_imm(start + len(code), b)
        code += frag
    # Inter-message gap (idle high)
    for _ in range(8):
        code += put_level_tick(1)
    code += far_jmp(0, start)
    return bytes(code)


def _parse_engine_id(log_engine: str | int | None) -> int:
    if log_engine is None:
        return DEFAULT_LOG_ENGINE
    if isinstance(log_engine, int):
        eid = log_engine
    else:
        s = str(log_engine).strip().upper()
        if s.startswith("E") and s[1:].isdigit():
            eid = int(s[1:])
        elif s.isdigit():
            eid = int(s)
        else:
            raise ValueError(f"lib_log: bad log_engine {log_engine!r}")
    if eid not in range(4):
        raise ValueError(f"lib_log: log_engine must be 0..3, got {eid}")
    return eid


def build_uart_banner(
    *,
    message: str = "log",
    log_engine: str | int | None = None,
    code_base: int = DEFAULT_CODE_BASE,
    flag_addr: int = DEFAULT_FLAG_ADDR,
    data_addr: int = DEFAULT_DATA_ADDR,
) -> EngineProgram:
    eid = _parse_engine_id(log_engine)
    blobs: list[bytes] = []
    labels: list[str] = []
    channels = [0, 0, 0, 0]
    pc = code_base
    for i in range(4):
        if i == eid:
            blob = program_uart_banner(pc, message)
            labels.append("LOG_UART_BANNER")
            channels[i] = 1  # UART TX
        else:
            blob = HALT_LE
            labels.append("HALT")
        blobs.append(blob)
        pc = (pc + len(blob) + 1) & ~1

    # Banner code is large; park unused mailbox after code (not 0x3C4).
    if flag_addr == DEFAULT_FLAG_ADDR and data_addr == DEFAULT_DATA_ADDR:
        flag_addr = (pc + 15) & ~15
        data_addr = flag_addr + 1

    return EngineProgram(
        code=blobs,
        channel_p=tuple(channels),
        code_base=code_base,
        flag_addr=flag_addr,
        data_addr=data_addr,
        flavor="log.uart_banner",
        labels=labels,
        notes=[
            f"lib_log.uart_banner: E{eid} CH1 TX {message!r}",
            "logging is .bin-only; RTL unchanged",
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
    "uart_banner": build_uart_banner,
}


def resolve(entry: str, **kwargs) -> EngineProgram:
    key = entry.strip().lower()
    if key.startswith("log."):
        key = key.split(".", 1)[1]
    if key not in ENTRIES:
        known = ", ".join(sorted(ENTRIES))
        raise KeyError(f"lib_log: unknown entry {entry!r} (known: {known})")
    return ENTRIES[key](**kwargs)
