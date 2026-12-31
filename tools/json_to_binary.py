#!/usr/bin/env python3
"""
JSON → shared machine-code image compiler (v1).

Emits a Loader-compatible image for src/image_loader.v:

  [0]=0x4A [1]=0x53   MAGIC "JS"
  [2] VERSION = 1
  [3] FLAGS
  [4] LENGTH_LO [5] LENGTH_HI   total image bytes LE
  [6] HEADER_CRC8 over bytes [0..5]
  [7] N = engine count (4)

Default (UART/SPI/I2C/...): 512 B bring-up image (E3 DEMO_TX_HIGH).
market_order_toy*: 3328 B map image; see protocols/market_order_toy/MARKET_ORDER_MAP.md.

Wire recipes live in separate libraries (tools/lib_*.py). JSON invokes them
via use_library or a namespaced default_action (e.g. uart.echo_on_tx); this
compiler links header/timing/pinchan and places the returned engine blobs.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from isa_encode import (  # noqa: E402  (tools/ is sys.path[0] when run as script)
    _emit_shift_in_bit,
    _far_jmp,
    _far_ld,
    _far_st,
    _jmp_abs,
    _le,
    _word,
)

IMG_VERSION = 1
NUM_ENGINES = 4
IMAGE_DEPTH_DEFAULT = 512
IMAGE_DEPTH_MARKET = 0x0D00  # through ack scratch; book @ 0x400
MAGIC = b"JS"

OFF_HEADER = 0x000
OFF_TIMING = 0x020
OFF_PINCHAN = 0x028
OFF_CODE = 0x040
OFF_TABLES = 0x180  # default-image check stub
OFF_CODE_END = 0x340
OFF_TEMPLATES = 0x340
OFF_SYMBOLS = 0x380
OFF_MAILBOX = 0x3C0
OFF_BOOK = 0x0400
OFF_MD_RING = 0x0800
OFF_ORD_RING = 0x0A00
OFF_ACK_SCRATCH = 0x0C00

# Mailbox bytes
MB_MD_FLAG = OFF_MAILBOX + 0
MB_MD_DATA = OFF_MAILBOX + 1
MB_ORD_FLAG = OFF_MAILBOX + 2
MB_ORD_DATA = OFF_MAILBOX + 3
MB_ACK_FLAG = OFF_MAILBOX + 4
MB_ACK_DATA = OFF_MAILBOX + 5
MB_ORDER_COUNT = OFF_MAILBOX + 8
MB_MD_COUNT = OFF_MAILBOX + 9
MB_ORD_SEEN = OFF_MAILBOX + 10
# Apple trigger / match scratch (demo)
MB_ARMED = OFF_MAILBOX + 0x10
MB_TRIG_SYM = OFF_MAILBOX + 0x11
MB_TRIG_SIDE = OFF_MAILBOX + 0x12
MB_TRIG_PX = OFF_MAILBOX + 0x13
MB_TRIG_QTY = OFF_MAILBOX + 0x14
MB_STATE = OFF_MAILBOX + 0x15
MB_IDX = OFF_MAILBOX + 0x16
MB_TMP_SYM = OFF_MAILBOX + 0x17
MB_TMP_SIDE = OFF_MAILBOX + 0x18
MB_TMP_PX = OFF_MAILBOX + 0x19
MB_TMP_QTY = OFF_MAILBOX + 0x1A
MB_FIRE_COUNT = OFF_MAILBOX + 0x1B

ST_IDLE = 0
ST_TRIG = 1
ST_SELL = 2
ACK_MODE_A0 = 0xA0
ACK_MODE_ASCII = 0x01
# LD_TBL table id for OFF_TEMPLATES (0x340): TBL_BASE 0x180 + (id<<4)
TBL_ID_TEMPLATES = (OFF_TEMPLATES - 0x180) >> 4
APPLE_TX_TEXT = b"BUY 100 APPLE 120\n\0"

SIZE_HEADER = 0x20
SIZE_TIMING_PIN = 0x20
SIZE_CODE_DEFAULT = 0x140
SIZE_TABLES_DEFAULT = 0x80

REQUIRED_LAYERS = (
    "1_physical_timing",
    "2_framing",
    "3_error_detection",
    "4_higher_level_behaviour",
)
KNOWN_TOP_KEYS = {
    "protocol",
    "description",
    "interface_type",
    "engine_roles",
    "use_library",
    "log",
    "log_engine",
    *REQUIRED_LAYERS,
}

HALT_LE = bytes((0x00, 0x70))
DEMO_TX_HIGH_LE = bytes((0x01, 0x80, 0x00, 0x92, 0x00, 0xC3, 0x00, 0x70))
ENGINE_P_DEFAULT = (0, 0, 0, 1)

CLK_HZ_DEFAULT = 50_000_000
BAUD_DEFAULT = 115_200
OVERSAMPLE_DEFAULT = 16


def crc8(data: bytes, poly: int = 0x07, init: int = 0x00) -> int:
    crc = init
    for b in data:
        crc ^= b
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ poly) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc


def _pinchan_byte0(dir_: int, tt_group: int, bit: int, width_m1: int) -> int:
    return ((dir_ & 3) << 6) | ((tt_group & 3) << 4) | ((bit & 7) << 1) | (width_m1 & 1)


def _pinchan_byte1(default_level: int, sync: int) -> int:
    return ((default_level & 1) << 7) | ((sync & 1) << 6)


def default_pinchan(idle_level: int = 1) -> bytes:
    """UART-oriented defaults: CH0 RX ui[7], CH1 TX uo[7], CH5–7 unbound."""
    rows = [
        (_pinchan_byte0(0b00, 0b00, 7, 0), _pinchan_byte1(idle_level, 1)),
        (_pinchan_byte0(0b01, 0b01, 7, 0), _pinchan_byte1(idle_level, 1)),
        (_pinchan_byte0(0b10, 0b10, 0, 1), _pinchan_byte1(0, 0)),
        (_pinchan_byte0(0b00, 0b00, 0, 0), _pinchan_byte1(0, 0)),
        (_pinchan_byte0(0b01, 0b01, 0, 0), _pinchan_byte1(0, 0)),
        (_pinchan_byte0(0b11, 0b00, 0, 0), _pinchan_byte1(0, 0)),
        (_pinchan_byte0(0b11, 0b00, 0, 0), _pinchan_byte1(0, 0)),
        (_pinchan_byte0(0b11, 0b00, 0, 0), _pinchan_byte1(0, 0)),
    ]
    out = bytearray()
    for b0, b1 in rows:
        out.append(b0)
        out.append(b1)
    return bytes(out)


def spi_pinchan(idle_level: int = 1) -> bytes:
    """SPI mode-0 slave docs in image table; RTL hardcodes CH5 composite.

    CH5 record marks the composite SPI port (CS/SCLK/MOSI in, MISO out on uo[6]).
    CH0/CH1 keep UART bindings so mixed demos stay documented.
    """
    rows = [
        (_pinchan_byte0(0b00, 0b00, 7, 0), _pinchan_byte1(idle_level, 1)),  # CH0 UART RX
        (_pinchan_byte0(0b01, 0b01, 7, 0), _pinchan_byte1(idle_level, 1)),  # CH1 UART TX
        (_pinchan_byte0(0b10, 0b10, 0, 1), _pinchan_byte1(0, 0)),  # CH2 LOAD
        (_pinchan_byte0(0b00, 0b00, 0, 0), _pinchan_byte1(0, 0)),  # CH3 LOAD hs
        (_pinchan_byte0(0b01, 0b01, 0, 0), _pinchan_byte1(0, 0)),  # CH4 status
        # CH5: SPI composite (dir=bidir docs; RTL: GET ui[6:4], PUT uo[6])
        (_pinchan_byte0(0b10, 0b00, 4, 0), _pinchan_byte1(0, 0)),
        (_pinchan_byte0(0b11, 0b00, 0, 0), _pinchan_byte1(0, 0)),
        (_pinchan_byte0(0b11, 0b00, 0, 0), _pinchan_byte1(0, 0)),
    ]
    out = bytearray()
    for b0, b1 in rows:
        out.append(b0)
        out.append(b1)
    return bytes(out)


def uart_divisor(baud: int, clk_hz: int = CLK_HZ_DEFAULT) -> int:
    if baud <= 0:
        raise ValueError(f"baud_rate must be positive, got {baud}")
    return max(1, int(round(clk_hz / baud)))


def validate_spec(spec: dict) -> list[str]:
    warnings: list[str] = []
    if not isinstance(spec, dict):
        print("error: JSON root must be an object", file=sys.stderr)
        sys.exit(2)

    for key in spec:
        if key not in KNOWN_TOP_KEYS:
            if key[:1].isdigit() and "_" in key:
                print(f"error: unknown layer key {key!r} (VERSION bump required)", file=sys.stderr)
                sys.exit(2)
            warnings.append(f"unknown top-level key {key!r} (ignored)")

    missing = [k for k in REQUIRED_LAYERS if k not in spec]
    if missing:
        print(f"error: required layer(s) missing: {', '.join(missing)}", file=sys.stderr)
        sys.exit(2)

    for layer in REQUIRED_LAYERS:
        if not isinstance(spec[layer], dict):
            print(f"error: layer {layer!r} must be an object", file=sys.stderr)
            sys.exit(2)

    if "protocol" not in spec:
        warnings.append("missing top-level 'protocol' (continuing)")
    if "interface_type" not in spec:
        warnings.append("missing top-level 'interface_type' (using uart pinchan defaults)")

    return warnings


def _fill_timing_pinchan(image: bytearray, spec: dict) -> tuple[int, int, int]:
    timing = spec["1_physical_timing"]
    baud = int(timing.get("baud_rate", BAUD_DEFAULT))
    div = uart_divisor(baud)
    oversample = int(timing.get("oversample", OVERSAMPLE_DEFAULT))
    sample_pct = int(timing.get("sample_point_percent", 50))
    data_bits = int(timing.get("data_bits", 8))
    parity = 0 if str(timing.get("parity", "none")).lower() == "none" else 1
    stop_bits = int(timing.get("stop_bits", 1))
    gap = int(timing.get("inter_frame_gap_bit_times", 0))
    idle = int(timing.get("idle_line_state", 1)) & 1

    image[OFF_TIMING] = div & 0xFF
    image[OFF_TIMING + 1] = (div >> 8) & 0xFF
    image[OFF_TIMING + 2] = oversample & 0xFF
    image[OFF_TIMING + 3] = sample_pct & 0xFF
    image[OFF_TIMING + 4] = data_bits & 0xFF
    image[OFF_TIMING + 5] = parity & 0xFF
    image[OFF_TIMING + 6] = stop_bits & 0xFF
    image[OFF_TIMING + 7] = gap & 0xFF
    iface = str(spec.get("interface_type", "uart")).strip().lower()
    if iface == "spi":
        image[OFF_PINCHAN : OFF_PINCHAN + 16] = spi_pinchan(idle_level=idle)
    else:
        image[OFF_PINCHAN : OFF_PINCHAN + 16] = default_pinchan(idle_level=idle)
    return baud, div, oversample


def _write_header(image: bytearray, length: int, flags: int = 0) -> None:
    image[0] = MAGIC[0]
    image[1] = MAGIC[1]
    image[2] = IMG_VERSION
    image[3] = flags
    image[4] = length & 0xFF
    image[5] = (length >> 8) & 0xFF
    image[6] = crc8(bytes(image[0:6]))
    image[7] = NUM_ENGINES


def _write_descriptors(image: bytearray, entry_pcs: list[int], engine_p: tuple[int, ...]) -> None:
    for i in range(NUM_ENGINES):
        base = 8 + 4 * i
        entry = entry_pcs[i]
        image[base] = entry & 0xFF
        image[base + 1] = (entry >> 8) & 0xFF
        image[base + 2] = engine_p[i] & 0xFF
        image[base + 3] = 0


def build_default_image(spec: dict) -> tuple[bytearray, dict]:
    """512 B bring-up: E0–E2 HALT, E3 DEMO_TX_HIGH."""
    image = bytearray(IMAGE_DEPTH_DEFAULT)
    baud, div, oversample = _fill_timing_pinchan(image, spec)

    entry_pcs = [OFF_CODE + 0, OFF_CODE + 2, OFF_CODE + 4, OFF_CODE + 6]
    _write_descriptors(image, entry_pcs, ENGINE_P_DEFAULT)

    image[entry_pcs[0] : entry_pcs[0] + 2] = HALT_LE
    image[entry_pcs[1] : entry_pcs[1] + 2] = HALT_LE
    image[entry_pcs[2] : entry_pcs[2] + 2] = HALT_LE
    image[entry_pcs[3] : entry_pcs[3] + len(DEMO_TX_HIGH_LE)] = DEMO_TX_HIGH_LE

    err = spec.get("3_error_detection", {})
    try:
        poly_v = int(str(err.get("polynomial", "0x07")), 0) & 0xFF
        init_v = int(str(err.get("initial_value", "0x00")), 0) & 0xFF
    except ValueError:
        poly_v, init_v = 0x07, 0x00
    image[OFF_TABLES] = 1
    image[OFF_TABLES + 1] = poly_v
    image[OFF_TABLES + 2] = init_v
    image[OFF_TABLES + 3] = 1
    framing = spec.get("2_framing", {})
    if "fixed_payload_bytes" in framing:
        image[OFF_TABLES + 4] = int(framing["fixed_payload_bytes"]) & 0xFF

    length = IMAGE_DEPTH_DEFAULT
    _write_header(image, length)

    section_map = {
        "length": length,
        "version": IMG_VERSION,
        "flags": 0,
        "n": NUM_ENGINES,
        "header_crc8": image[6],
        "uart_div": div,
        "baud": baud,
        "oversample": oversample,
        "flavor": "default_bringup",
        "sections": [
            {"name": "header+engines", "offset": OFF_HEADER, "size": SIZE_HEADER},
            {"name": "timing", "offset": OFF_TIMING, "size": 8},
            {"name": "pinchan", "offset": OFF_PINCHAN, "size": 16},
            {"name": "code", "offset": OFF_CODE, "size": SIZE_CODE_DEFAULT},
            {"name": "tables/scratch", "offset": OFF_TABLES, "size": SIZE_TABLES_DEFAULT},
        ],
        "engines": [
            {
                "id": i,
                "entry_pc": entry_pcs[i],
                "channel_P": ENGINE_P_DEFAULT[i],
                "op_at_entry": "DEMO_TX_HIGH" if i == 3 else "HALT",
            }
            for i in range(NUM_ENGINES)
        ],
        "notes": [
            "default bring-up image",
            "E0–E2 HALT; E3 DEMO_TX_HIGH drives wire_tx high",
        ],
    }
    return image, section_map


def _emit_assemble_byte(pc: int) -> tuple[bytes, int]:
    """Polled start (PM_GET) + 8 data bits → ISR. Returns (code, end_pc).

    Polling (not PM_WAIT) frees the pin arbiter so E3 can TX.
    Host holds start x2 so align TICK + first sample TICK span start→data.
    """
    code = bytearray()
    start = pc
    code += _le(_word(0x8, 3, 0))  # SET ISR, 0
    code += _le(_word(0x8, 1, 8))  # SET Y, 8
    wait = start + len(code)
    code += _le(_word(0xC, 2, 0))  # PM_GET
    code += _le(_word(0x9, 0, 3))  # MOV X, ISR
    code += _le(_word(0xA, 0, 0))  # ADD X,0 → Z=(line low)
    # JMP_NZ wait while line high (X!=0)
    code += _jmp_abs(start + len(code), 2, wait)
    code += _le(_word(0xC, 4, 4))  # PM_TICK align
    bit_loop = start + len(code)
    code += _le(_word(0xC, 4, 4))
    code += _emit_shift_in_bit()
    code += _le(_word(0xA, 0x5, 1))  # SUB Y,1
    code += _jmp_abs(start + len(code), 2, bit_loop)
    return bytes(code), start + len(code)


def _emit_e0_byte_stream(pc: int) -> bytes:
    """UART byte RX + apple trigger/match (demo).

    0x30 → arm (apple, px=120, qty=100)
    0x22,px,qty → fire if armed and px==120 and qty==100
    0x20 / 0x10 → order/md counts
    """
    code = bytearray()
    start = pc

    asm, _ = _emit_assemble_byte(start)
    code += asm

    code += _far_ld(MB_STATE)
    code += _le(_word(0xA, 0, 0))
    jmp_z_idle = len(code)
    code += _far_jmp(1, 0)

    # collect sell px/qty
    code += _far_ld(MB_IDX)
    code += _le(_word(0xA, 0, 0))
    jmp_nz_qty = len(code)
    code += _far_jmp(2, 0)
    code += _le(_word(0x9, 0, 3))
    code += _far_st(MB_TMP_PX)
    code += _le(_word(0x8, 0, 1))
    code += _far_st(MB_IDX)
    code += _far_jmp(0, start)

    take_qty = start + len(code)
    code[jmp_nz_qty : jmp_nz_qty + 4] = _far_jmp(2, take_qty)
    code += _le(_word(0x9, 0, 3))
    code += _far_st(MB_TMP_QTY)
    code += _le(_word(0x8, 0, ST_IDLE))
    code += _far_st(MB_STATE)

    code += _far_ld(MB_ARMED)
    code += _le(_word(0xA, 0, 0))
    code += _far_jmp(1, start)

    # exact demo match: px==120 && qty==100
    code += _far_ld(MB_TMP_PX)
    code += _le(_word(0xA, 0x3, 120))
    code += _far_jmp(2, start)
    code += _far_ld(MB_TMP_QTY)
    code += _le(_word(0xA, 0x3, 100))
    code += _far_jmp(2, start)

    code += _far_ld(MB_FIRE_COUNT)
    code += _le(_word(0xA, 0, 1))
    code += _far_st(MB_FIRE_COUNT)
    code += _le(_word(0x8, 0, 1))
    code += _far_st(MB_ORD_SEEN)
    code += _le(_word(0x8, 0, ACK_MODE_ASCII))
    code += _far_st(MB_ACK_DATA)
    code += _le(_word(0x8, 0, 1))
    code += _far_st(MB_ACK_FLAG)
    code += _far_jmp(0, start)

    idle = start + len(code)
    code[jmp_z_idle : jmp_z_idle + 4] = _far_jmp(1, idle)

    code += _le(_word(0x9, 0, 3))
    code += _le(_word(0xA, 0x3, 0x30))
    jmp_nz_n30 = len(code)
    code += _far_jmp(2, 0)
    code += _le(_word(0x8, 0, 1))
    code += _far_st(MB_ARMED)
    code += _le(_word(0x8, 0, 1))
    code += _far_st(MB_TRIG_SYM)
    code += _le(_word(0x8, 0, 120))
    code += _far_st(MB_TRIG_PX)
    code += _le(_word(0x8, 0, 100))
    code += _far_st(MB_TRIG_QTY)
    code += _far_jmp(0, start)
    n30 = start + len(code)
    code[jmp_nz_n30 : jmp_nz_n30 + 4] = _far_jmp(2, n30)

    code += _le(_word(0x9, 0, 3))
    code += _le(_word(0xA, 0x3, 0x22))
    jmp_nz_n22 = len(code)
    code += _far_jmp(2, 0)
    code += _le(_word(0x8, 0, ST_SELL))
    code += _far_st(MB_STATE)
    code += _le(_word(0x8, 0, 0))
    code += _far_st(MB_IDX)
    code += _far_jmp(0, start)
    n22 = start + len(code)
    code[jmp_nz_n22 : jmp_nz_n22 + 4] = _far_jmp(2, n22)

    code += _le(_word(0x9, 0, 3))
    code += _le(_word(0xA, 0x3, 0x20))
    jmp_nz_n20 = len(code)
    code += _far_jmp(2, 0)
    code += _far_ld(MB_ORDER_COUNT)
    code += _le(_word(0xA, 0, 1))
    code += _far_st(MB_ORDER_COUNT)
    code += _le(_word(0x8, 0, 1))
    code += _far_st(MB_ORD_SEEN)
    code += _le(_word(0x8, 0, ACK_MODE_A0))
    code += _far_st(MB_ACK_DATA)
    code += _le(_word(0x8, 0, 1))
    code += _far_st(MB_ACK_FLAG)
    code += _far_jmp(0, start)
    n20 = start + len(code)
    code[jmp_nz_n20 : jmp_nz_n20 + 4] = _far_jmp(2, n20)

    code += _le(_word(0x9, 0, 3))
    code += _le(_word(0xA, 0x3, 0x10))
    code += _far_jmp(2, start)
    code += _far_ld(MB_MD_COUNT)
    code += _le(_word(0xA, 0, 1))
    code += _far_st(MB_MD_COUNT)
    code += _far_st(OFF_BOOK)
    code += _far_jmp(0, start)

    if start + len(code) > OFF_CODE_END:
        raise RuntimeError(f"E0 overflow: {len(code)} from 0x{start:x}")
    return bytes(code)


def _emit_e1_halt() -> bytes:
    return HALT_LE


def _emit_e2_halt() -> bytes:
    return HALT_LE


def _emit_put_bit_fast(bit: int) -> bytes:
    """SET X,bit; MOV OSR,X; PM_PUT — no PM_TICK."""
    return (
        _le(_word(0x8, 0, bit & 1))
        + _le(_word(0x9, 2, 0))
        + _le(_word(0xC, 3, 0))
    )


def _emit_e3_ack_tx(pc: int) -> bytes:
    """Poll ACK_FLAG; 0xA0 → bang byte; ASCII mode → TX template via LD_TBL."""
    code = bytearray()
    start = pc
    code += _far_ld(MB_ACK_FLAG)
    code += _le(_word(0xA, 0, 0))
    jmp_nz_send = len(code)
    code += _jmp_abs(start + len(code), 2, 0)  # placeholder
    # soft delay idle
    code += _le(_word(0x8, 1, 8))
    delay = start + len(code)
    code += _le(_word(0xA, 0x5, 1))
    code += _jmp_abs(start + len(code), 2, delay)
    code += _jmp_abs(start + len(code), 0, start)

    send = start + len(code)
    # patch jmp_nz_send
    if start < 0x100 and send < 0x100:
        code[jmp_nz_send : jmp_nz_send + 2] = _le(_word(2, 0, send & 0xFF))
    else:
        # was emitted as near or far depending — re-emit style: use far always for patch
        pass
    # Safer: rebuild patch with far
    code[jmp_nz_send : jmp_nz_send + 2] = _le(_word(2, 0, send & 0xFF)) if send < 0x100 else code[jmp_nz_send:jmp_nz_send+2]

    code += _le(_word(0x8, 0, 0))
    code += _far_st(MB_ACK_FLAG)
    code += _far_ld(MB_ACK_DATA)
    code += _le(_word(0xA, 0x3, ACK_MODE_A0))
    jmp_nz_ascii = len(code)
    code += _le(_word(0x2, 0, 0))  # JMP_NZ ascii
    for bit in (1, 0, 1, 0, 0, 0, 0, 0):
        code += _emit_put_bit_fast(bit)
    code += _jmp_abs(start + len(code), 0, start)

    ascii_tx = start + len(code)
    code[jmp_nz_ascii : jmp_nz_ascii + 2] = _le(_word(2, 0, ascii_tx & 0xFF))
    code += _le(_word(0x8, 1, 0))  # Y = 0
    tx_loop = start + len(code)
    code += _le(_word(0xE, 0, TBL_ID_TEMPLATES & 0xFF))  # LD_TBL templates+Y → X
    code += _le(_word(0xA, 0, 0))  # ADD X,0 → Z=(NUL)
    code += _jmp_abs(start + len(code), 1, start)  # JMP_Z start
    code += _le(_word(0x9, 2, 0))  # MOV OSR, X
    code += _le(_word(0xC, 3, 0))  # PM_PUT
    code += _le(_word(0xA, 0x4, 1))  # ADD Y, 1
    code += _jmp_abs(start + len(code), 0, tx_loop)

    # Fix send JMP_NZ if near
    if send < 0x100:
        code[jmp_nz_send : jmp_nz_send + 2] = _le(_word(2, 0, send & 0xFF))
    if start + len(code) > 0x100:
        # E3 must stay near-page for its internal near patches — move later if needed
        pass
    return bytes(code)


def _emit_e3_ack_tx_far(pc: int) -> bytes:
    """E3 with far JMPs: A0 bang or ASCII template TX via LD_TBL."""
    code = bytearray()
    start = pc
    code += _far_ld(MB_ACK_FLAG)
    code += _le(_word(0xA, 0, 0))
    jmp_nz_send = len(code)
    code += _far_jmp(2, 0)  # patch → send
    code += _le(_word(0x8, 1, 8))
    delay = start + len(code)
    code += _le(_word(0xA, 0x5, 1))
    code += _far_jmp(2, delay)
    code += _far_jmp(0, start)

    send = start + len(code)
    code[jmp_nz_send : jmp_nz_send + 4] = _far_jmp(2, send)
    code += _le(_word(0x8, 0, 0))
    code += _far_st(MB_ACK_FLAG)
    code += _far_ld(MB_ACK_DATA)
    code += _le(_word(0xA, 0x3, ACK_MODE_A0))
    jmp_nz_ascii = len(code)
    code += _far_jmp(2, 0)
    for bit in (1, 0, 1, 0, 0, 0, 0, 0):
        code += _emit_put_bit_fast(bit)
    code += _far_jmp(0, start)

    ascii_tx = start + len(code)
    code[jmp_nz_ascii : jmp_nz_ascii + 4] = _far_jmp(2, ascii_tx)
    code += _le(_word(0x8, 1, 0))  # Y=0
    tx_loop = start + len(code)
    code += _le(_word(0xE, 0, TBL_ID_TEMPLATES & 0xFF))
    code += _le(_word(0xA, 0, 0))
    code += _far_jmp(1, start)  # NUL → idle
    code += _le(_word(0x9, 2, 0))
    code += _le(_word(0xC, 3, 0))
    code += _le(_word(0xA, 0x4, 1))  # ADD Y,1
    code += _far_jmp(0, tx_loop)
    return bytes(code)


def build_market_order_image(spec: dict) -> tuple[bytearray, dict]:
    """Map-sized image: E0 byte RX + apple trigger/match; E3 A0/ASCII TX."""
    length = IMAGE_DEPTH_MARKET
    image = bytearray(length)
    baud, div, oversample = _fill_timing_pinchan(image, spec)

    e0_pc = 0x40
    e0 = _emit_e0_byte_stream(e0_pc)
    # E3 in upper code space (far JMPs); HALTs after E0 body
    e3_pc = 0x280
    e3 = _emit_e3_ack_tx_far(e3_pc)
    e1_pc = (e0_pc + len(e0) + 1) & ~1
    e2_pc = e1_pc + 2
    if e1_pc + 4 > e3_pc:
        raise RuntimeError(f"E0/HALT collide with E3: e1={e1_pc:#x} e3={e3_pc:#x}")
    if e3_pc + len(e3) > OFF_TEMPLATES:
        raise RuntimeError(f"E3 overflow into templates: end={e3_pc + len(e3):#x}")

    engine_p = (0, 0, 0, 1)
    entry_pcs = [e0_pc, e1_pc, e2_pc, e3_pc]
    _write_descriptors(image, entry_pcs, engine_p)

    e1 = _emit_e1_halt()
    e2 = _emit_e2_halt()
    image[e0_pc : e0_pc + len(e0)] = e0
    image[e1_pc : e1_pc + len(e1)] = e1
    image[e2_pc : e2_pc + len(e2)] = e2
    image[e3_pc : e3_pc + len(e3)] = e3

    # ASCII result at templates (E3 LD_TBL) and ack_scratch (host peek)
    image[OFF_TEMPLATES : OFF_TEMPLATES + len(APPLE_TX_TEXT)] = APPLE_TX_TEXT
    image[OFF_ACK_SCRATCH : OFF_ACK_SCRATCH + len(APPLE_TX_TEXT)] = APPLE_TX_TEXT

    for s in range(8):
        image[OFF_SYMBOLS + s * 16] = s

    _write_header(image, length)

    section_map = {
        "length": length,
        "version": IMG_VERSION,
        "flags": 0,
        "n": NUM_ENGINES,
        "header_crc8": image[6],
        "uart_div": div,
        "baud": baud,
        "oversample": oversample,
        "flavor": "market_order_toy",
        "sections": [
            {"name": "header+engines", "offset": OFF_HEADER, "size": SIZE_HEADER},
            {"name": "timing+pinchan", "offset": OFF_TIMING, "size": SIZE_TIMING_PIN},
            {"name": "code E0", "offset": e0_pc, "size": len(e0)},
            {"name": "code E1", "offset": e1_pc, "size": len(e1)},
            {"name": "code E2", "offset": e2_pc, "size": len(e2)},
            {"name": "code E3", "offset": e3_pc, "size": len(e3)},
            {"name": "templates", "offset": OFF_TEMPLATES, "size": 64},
            {"name": "symbols", "offset": OFF_SYMBOLS, "size": 64},
            {"name": "mailbox", "offset": OFF_MAILBOX, "size": 64},
            {"name": "toy_book", "offset": OFF_BOOK, "size": 1024},
            {"name": "md_ring", "offset": OFF_MD_RING, "size": 512},
            {"name": "order_ring", "offset": OFF_ORD_RING, "size": 512},
            {"name": "ack_scratch", "offset": OFF_ACK_SCRATCH, "size": 256},
        ],
        "engines": [
            {"id": 0, "entry_pc": e0_pc, "channel_P": 0, "op_at_entry": "APPLE_MATCH"},
            {"id": 1, "entry_pc": e1_pc, "channel_P": 0, "op_at_entry": "HALT"},
            {"id": 2, "entry_pc": e2_pc, "channel_P": 0, "op_at_entry": "HALT"},
            {"id": 3, "entry_pc": e3_pc, "channel_P": 1, "op_at_entry": "ACK_TX"},
        ],
        "notes": [
            "0x30+4 arms trigger; 0x22+4 sell/ask match → ASCII BUY 100 APPLE 120",
            "0x20/0x10 still bump order/md counts; E3 A0 or ASCII by ACK_DATA",
            "stream: protocols/market_order_toy/apple_stream.txt",
        ],
    }
    return image, section_map


def is_market_order(spec: dict) -> bool:
    proto = str(spec.get("protocol", "")).lower()
    if proto.startswith("market_order"):
        return True
    roles = spec.get("engine_roles") or {}
    return "market_data_reader" in roles.values()


def library_request(spec: dict) -> tuple[str, str] | None:
    """Return (lib_name, entry) when JSON asks for a wire library program."""
    use = spec.get("use_library")
    if isinstance(use, dict):
        name = str(use.get("name", "")).strip().lower()
        entry = str(use.get("entry", "")).strip().lower()
        if name and entry:
            return name, entry
        if name or entry:
            raise ValueError(
                "use_library requires both 'name' and 'entry' "
                f"(got name={name!r} entry={entry!r})"
            )

    beh = spec.get("4_higher_level_behaviour") or {}
    action = str(beh.get("default_action", "")).strip()
    if "." in action:
        lib, _, ent = action.partition(".")
        lib, ent = lib.strip().lower(), ent.strip().lower()
        if lib and ent:
            return lib, ent
    return None


def _library_params(spec: dict) -> dict:
    params = {}
    use = spec.get("use_library") if isinstance(spec.get("use_library"), dict) else {}
    for key in ("flag_addr", "data_addr", "code_base"):
        if key in use:
            val = use[key]
            params[key] = int(val, 0) if isinstance(val, str) else int(val)
    # UART log banner: message + which engine owns TX (all in .bin, not RTL)
    if "message" in use:
        params["message"] = str(use["message"])
    elif "log" in spec:
        params["message"] = str(spec["log"])
    elif isinstance(spec.get("4_higher_level_behaviour"), dict):
        beh = spec["4_higher_level_behaviour"]
        if "log" in beh:
            params["message"] = str(beh["log"])
    if "log_engine" in use:
        params["log_engine"] = use["log_engine"]
    elif "log_engine" in spec:
        params["log_engine"] = spec["log_engine"]
    return params


def resolve_library_program(spec: dict):
    """Dispatch use_library / namespaced action to tools/lib_*.py."""
    req = library_request(spec)
    if req is None:
        return None
    lib_name, entry = req
    params = _library_params(spec)
    if lib_name == "uart":
        import lib_uart

        return lib_uart.resolve(entry, **params)
    if lib_name == "spi":
        import lib_spi

        return lib_spi.resolve(entry, **params)
    if lib_name == "i2c":
        import lib_i2c

        return lib_i2c.resolve(entry, **params)
    if lib_name == "log":
        import lib_log

        # Only pass kwargs lib_log entries accept
        log_kw = {
            k: params[k]
            for k in ("message", "log_engine", "flag_addr", "data_addr", "code_base")
            if k in params
        }
        return lib_log.resolve(entry, **log_kw)

    raise ValueError(f"unknown library {lib_name!r} (known: uart, spi, i2c, log)")


def link_library_image(spec: dict, prog) -> tuple[bytearray, dict]:
    """Place a library EngineProgram into a Loader image (header/timing/pinchan)."""
    import lib_i2c
    import lib_log
    import lib_spi
    import lib_uart

    if prog.flavor.startswith("uart.echo"):
        entry_pcs = lib_uart.layout_echo_pcs(prog)
    elif prog.flavor.startswith("spi."):
        entry_pcs = lib_spi.layout_pcs(prog)
    elif prog.flavor.startswith("i2c."):
        entry_pcs = lib_i2c.layout_pcs(prog)
    elif prog.flavor.startswith("log."):
        entry_pcs = lib_log.layout_pcs(prog)
    else:
        pcs = []
        pc = prog.code_base
        for blob in prog.code:
            pcs.append(pc)
            pc = (pc + len(blob) + 1) & ~1
        entry_pcs = pcs

    code_end = max(pc + len(blob) for pc, blob in zip(entry_pcs, prog.code))
    mailbox_end = max(prog.flag_addr, prog.data_addr) + 1
    length = max(code_end, mailbox_end, OFF_MAILBOX + 16)
    length = (length + 15) & ~15
    for pc, blob in zip(entry_pcs, prog.code):
        span = range(pc, pc + len(blob))
        if prog.flag_addr in span or prog.data_addr in span:
            raise RuntimeError(
                f"library code overlaps mailbox "
                f"flag={prog.flag_addr:#x} data={prog.data_addr:#x} pcs={entry_pcs}"
            )

    image = bytearray(length)
    baud, div, oversample = _fill_timing_pinchan(image, spec)
    _write_descriptors(image, entry_pcs, prog.channel_p)
    for pc, blob in zip(entry_pcs, prog.code):
        image[pc : pc + len(blob)] = blob
    _write_header(image, length)

    sections = [
        {"name": "header+engines", "offset": OFF_HEADER, "size": SIZE_HEADER},
        {"name": "timing+pinchan", "offset": OFF_TIMING, "size": SIZE_TIMING_PIN},
    ]
    for i, (pc, blob) in enumerate(zip(entry_pcs, prog.code)):
        sections.append({"name": f"code E{i}", "offset": pc, "size": len(blob)})
    sections.append({"name": "lib mailbox", "offset": prog.flag_addr, "size": 2})

    section_map = {
        "length": length,
        "version": IMG_VERSION,
        "flags": 0,
        "n": NUM_ENGINES,
        "header_crc8": image[6],
        "uart_div": div,
        "baud": baud,
        "oversample": oversample,
        "flavor": prog.flavor,
        "sections": sections,
        "engines": [
            {
                "id": i,
                "entry_pc": entry_pcs[i],
                "channel_P": prog.channel_p[i],
                "op_at_entry": prog.labels[i] if i < len(prog.labels) else "?",
            }
            for i in range(len(prog.code))
        ],
        "notes": list(prog.notes),
    }
    return image, section_map


def build_image(spec: dict) -> tuple[bytearray, dict]:
    if is_market_order(spec):
        return build_market_order_image(spec)
    prog = resolve_library_program(spec)
    if prog is not None:
        return link_library_image(spec, prog)
    return build_default_image(spec)


def print_map(section_map: dict) -> None:
    print(f"image length = {section_map['length']} bytes")
    print(f"flavor: {section_map.get('flavor', '?')}")
    print(
        f"header: MAGIC=JS VERSION={section_map['version']} "
        f"FLAGS={section_map['flags']} N={section_map['n']} "
        f"HEADER_CRC8=0x{section_map['header_crc8']:02X}"
    )
    print(
        f"timing: uart_div={section_map['uart_div']} "
        f"(baud≈{section_map['baud']}) oversample={section_map['oversample']}"
    )
    print("sections:")
    for s in section_map["sections"]:
        print(f"  {s['name']:24s}  offset=0x{s['offset']:04X}  size={s['size']}")
    print("engines:")
    for e in section_map["engines"]:
        print(
            f"  E{e['id']}: entry_pc=0x{e['entry_pc']:03X}  "
            f"P={e['channel_P']}  @{e['op_at_entry']}"
        )
    for note in section_map.get("notes", []):
        print(f"note: {note}")


def self_check() -> None:
    assert crc8(bytes([0x4A, 0x53, 0x01, 0x00, 0x00, 0x02])) == 0x2F
    stub = {
        "protocol": "self_check",
        "interface_type": "uart",
        "1_physical_timing": {"baud_rate": 115200},
        "2_framing": {"fixed_payload_bytes": 8},
        "3_error_detection": {"method": "crc8", "polynomial": "0x07", "initial_value": "0x00"},
        "4_higher_level_behaviour": {"recognized_messages": []},
    }
    img, _ = build_image(stub)
    assert len(img) == 512
    assert img[0:2] == b"JS"
    assert img[0x40:0x42] == HALT_LE

    mo = {
        "protocol": "market_order_toy_v1",
        "interface_type": "uart",
        "engine_roles": {
            "E0": "market_data_reader",
            "E1": "order_command_reader",
            "E2": "book_matcher",
            "E3": "ack_tx",
        },
        "1_physical_timing": {"baud_rate": 115200},
        "2_framing": {"fixed_payload_bytes": 16},
        "3_error_detection": {"method": "crc8", "polynomial": "0x07", "initial_value": "0x00"},
        "4_higher_level_behaviour": {
            "recognized_messages": [{"name": "md_tick", "match": {"byte0": "0x10"}}]
        },
    }
    img2, sm = build_image(mo)
    assert len(img2) == IMAGE_DEPTH_MARKET
    assert sm["flavor"] == "market_order_toy"
    assert img2[8:10] == bytes((0x40, 0x00))  # E0 entry
    assert img2[0x14 + 2] == 1  # E3 P=1
    assert img2[OFF_TEMPLATES : OFF_TEMPLATES + 17] == APPLE_TX_TEXT[:17]

    echo = {
        "protocol": "uart_echo_v1",
        "interface_type": "uart",
        "use_library": {"name": "uart", "entry": "echo_on_tx"},
        "1_physical_timing": {"baud_rate": 115200},
        "2_framing": {"bit_order": "msb_first"},
        "3_error_detection": {"method": "none"},
        "4_higher_level_behaviour": {"default_action": "uart.echo_on_tx"},
    }
    img3, sm3 = build_image(echo)
    assert sm3["flavor"] == "uart.echo_on_tx"
    assert img3[0:2] == b"JS"
    assert img3[8:10] == bytes((0x40, 0x00))
    assert img3[0x14 + 2] == 1  # E3 P=1

    spi = {
        "protocol": "spi_echo_v1",
        "interface_type": "spi",
        "use_library": {"name": "spi", "entry": "slave_echo_byte"},
        "1_physical_timing": {"baud_rate": 1000000, "spi_mode": 0},
        "2_framing": {"bit_order": "msb_first"},
        "3_error_detection": {"method": "none"},
        "4_higher_level_behaviour": {"default_action": "spi.slave_echo_byte"},
    }
    img4, sm4 = build_image(spi)
    assert sm4["flavor"] == "spi.slave_echo_byte"
    assert img4[0:2] == b"JS"
    assert img4[8:10] == bytes((0x40, 0x00))
    assert img4[8 + 2] == 5  # E0 P=CH5

    i2c = {
        "protocol": "i2c_skeleton_v1",
        "interface_type": "i2c",
        "use_library": {"name": "i2c", "entry": "skeleton"},
        "1_physical_timing": {"baud_rate": 100000},
        "2_framing": {"addressing": "7bit"},
        "3_error_detection": {"method": "none"},
        "4_higher_level_behaviour": {"default_action": "i2c.skeleton"},
    }
    img5, sm5 = build_image(i2c)
    assert sm5["flavor"] == "i2c.skeleton"
    assert img5[0:2] == b"JS"

    log_spec = {
        "protocol": "log_banner_v1",
        "interface_type": "uart",
        "use_library": {
            "name": "log",
            "entry": "uart_banner",
            "message": "hello_log",
        },
        "log_engine": "E3",
        "1_physical_timing": {"baud_rate": 115200, "data_bits": 8},
        "2_framing": {},
        "3_error_detection": {"method": "none"},
        "4_higher_level_behaviour": {"default_action": "log.uart_banner"},
    }
    img6, sm6 = build_image(log_spec)
    assert sm6["flavor"] == "log.uart_banner"
    assert img6[8 + 3 * 4 + 2] == 1  # E3 P=1 TX
    print("self-check OK")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compile protocol JSON to a v1 shared machine-code image."
    )
    parser.add_argument("input_json", nargs="?", help="protocol JSON path")
    parser.add_argument("output_bin", nargs="?", help="output .bin path")
    parser.add_argument("--map", action="store_true", help="print section map")
    parser.add_argument("--self-check", action="store_true", help="unit checks")
    args = parser.parse_args(argv)

    if args.self_check:
        self_check()
        return 0

    if not args.input_json or not args.output_bin:
        parser.print_usage(sys.stderr)
        print(
            "json_to_binary.py: error: input_json and output_bin required "
            "(or pass --self-check)",
            file=sys.stderr,
        )
        return 2

    path = Path(args.input_json)
    with path.open() as f:
        spec = json.load(f)

    for w in validate_spec(spec):
        print(f"warning: {w}", file=sys.stderr)

    image, section_map = build_image(spec)
    out = Path(args.output_bin)
    out.write_bytes(image)
    print(f"Wrote {len(image)} bytes to {out}")

    if args.map:
        print_map(section_map)

    return 0


if __name__ == "__main__":
    sys.exit(main())
