#!/usr/bin/env python3
"""I²C wire library — skeleton (not yet a full slave on the wire).

JSON may invoke this so the toolchain path matches UART/SPI. The skeleton
emits a valid Loader image with all engines HALTed and documents the planned
pin map. Full start/stop/ack bit-bang is a follow-on entry.

Invoke:

  "use_library": { "name": "i2c", "entry": "skeleton" }

or:

  "default_action": "i2c.skeleton"
"""

from __future__ import annotations

from dataclasses import dataclass, field

from isa_encode import le, word

DEFAULT_FLAG_ADDR = 0x3C4
DEFAULT_DATA_ADDR = 0x3C5
DEFAULT_CODE_BASE = 0x40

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


def build_skeleton(
    *,
    code_base: int = DEFAULT_CODE_BASE,
    flag_addr: int = DEFAULT_FLAG_ADDR,
    data_addr: int = DEFAULT_DATA_ADDR,
) -> EngineProgram:
    """Valid image: four HALTs. No open-drain I²C wire behaviour yet."""
    e0 = HALT_LE
    e1 = HALT_LE
    e2 = HALT_LE
    e3 = HALT_LE
    return EngineProgram(
        code=[e0, e1, e2, e3],
        channel_p=(0, 0, 0, 0),
        code_base=code_base,
        flag_addr=flag_addr,
        data_addr=data_addr,
        flavor="i2c.skeleton",
        labels=["I2C_SKELETON", "HALT", "HALT", "HALT"],
        notes=[
            "lib_i2c.skeleton: compile/link path only — engines HALT",
            "planned pins (not wired in RTL yet): SCL/SDA on spare UI/UO or UIO",
            "next entry: slave_addr_ack / slave_echo_byte with open-drain PUT",
            f"mailbox reserved flag={flag_addr:#x} data={data_addr:#x}",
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
    "skeleton": build_skeleton,
}


def resolve(entry: str, **kwargs) -> EngineProgram:
    key = entry.strip().lower()
    if key.startswith("i2c."):
        key = key.split(".", 1)[1]
    if key not in ENTRIES:
        known = ", ".join(sorted(ENTRIES))
        raise KeyError(f"lib_i2c: unknown entry {entry!r} (known: {known})")
    return ENTRIES[key](**kwargs)
