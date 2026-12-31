#!/usr/bin/env python3
"""
JSON → shared machine-code image compiler (v1 / market_order emit).

Emits a Loader-compatible image for src/image_loader.v:

  [0]=0x4A [1]=0x53   MAGIC "JS"
  [2] VERSION = 1
  [3] FLAGS
  [4] LENGTH_LO [5] LENGTH_HI   total image bytes LE
  [6] HEADER_CRC8 over bytes [0..5]
  [7] N = engine count (4)

Default (UART/SPI/I2C/…): 512 B bring-up image (E3 DEMO_TX_HIGH).
market_order_toy*: 3328 B map image — E0 UART-ish BYTE_STREAM (start+8 data),
E3 soft-paced ACK_TX_A0; see protocols/MARKET_ORDER_MAP.md.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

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


def _word(op: int, a: int, b: int) -> int:
    return ((op & 0xF) << 12) | ((a & 0xF) << 8) | (b & 0xFF)


def _le(word: int) -> bytes:
    return bytes((word & 0xFF, (word >> 8) & 0xFF))


def _far_ld(addr: int) -> bytes:
    """LD X ← MEM[addr] (far)."""
    return _le(_word(0xD, 0x8, 0)) + bytes((addr & 0xFF, (addr >> 8) & 0xFF))


def _far_st(addr: int) -> bytes:
    """ST MEM[addr] ← X (far)."""
    return _le(_word(0xD, 0x9, 0)) + bytes((addr & 0xFF, (addr >> 8) & 0xFF))


def _pinchan_byte0(dir_: int, tt_group: int, bit: int, width_m1: int) -> int:
    return ((dir_ & 3) << 6) | ((tt_group & 3) << 4) | ((bit & 7) << 1) | (width_m1 & 1)


def _pinchan_byte1(default_level: int, sync: int) -> int:
    return ((default_level & 1) << 7) | ((sync & 1) << 6)


def default_pinchan(idle_level: int = 1) -> bytes:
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


def _emit_shift_in_bit() -> bytes:
    """Sample pin → C, then IN_SHIFT into ISR. Preserves Y (bit counter); uses OSR as temp."""
    code = bytearray()
    code += _le(_word(0x9, 0, 3))  # MOV X, ISR (save acc)
    code += _le(_word(0xC, 2, 0))  # PM_GET → ISR = {7'b0, pin}
    code += _le(_word(0x9, 2, 3))  # MOV OSR, ISR (bit temp)
    code += _le(_word(0x9, 3, 0))  # MOV ISR, X (restore acc)
    code += _le(_word(0x9, 0, 2))  # MOV X, OSR
    code += _le(_word(0xA, 0, 0xFF))  # ADD X,0xFF → C=(bit==1)
    code += _le(_word(0xB, 0x8, 0))  # IN_SHIFT 1 into ISR
    return bytes(code)


def _emit_e0_byte_stream(pc: int) -> bytes:
    """UART-ish: wait FALL start bit, then BIT_TICK×8 MSB-first; 0x20→order; 0x10→md."""
    # start: SET ISR,0; SET Y,8; PM_WAIT FALL; PM_TICK (consume start);
    # bit_loop: PM_TICK; shift_in; SUB Y,1; JMP_NZ bit_loop;
    # then classify byte → order/md/ignore; JMP start
    code = bytearray()
    start = pc
    code += _le(_word(0x8, 3, 0))  # SET ISR, 0
    code += _le(_word(0x8, 1, 8))  # SET Y, 8
    code += _le(_word(0xC, 1, 0))  # PM_WAIT LEVEL0 (start bit low)
    code += _le(_word(0xC, 4, 4))  # PM_TICK — align to next bit period
    bit_loop = start + len(code)
    code += _le(_word(0xC, 4, 4))  # PM_TICK BIT_TICK
    code += _emit_shift_in_bit()
    code += _le(_word(0xA, 0x5, 1))  # ALU SUB Y, 1 (dst Y, SUB)
    code += _le(_word(0x2, 0, bit_loop & 0xFF))  # JMP_NZ bit_loop

    # Byte ready in ISR
    code += _le(_word(0x9, 0, 3))  # MOV X, ISR
    code += _le(_word(0xA, 0x3, 0x20))  # XOR X, 0x20
    # JMP_NZ check_md — patch after we know offset
    jmp_nz_md_at = len(code)
    code += _le(_word(0x2, 0, 0))  # placeholder

    # order path
    code += _far_ld(MB_ORDER_COUNT)
    code += _le(_word(0xA, 0, 1))  # ADD X, 1
    code += _far_st(MB_ORDER_COUNT)
    code += _le(_word(0x8, 0, 1))
    code += _far_st(MB_ORD_SEEN)  # sticky seen
    code += _le(_word(0x8, 0, 1))
    code += _far_st(MB_ACK_FLAG)
    code += _le(_word(0x8, 0, 0xA0))
    code += _far_st(MB_ACK_DATA)
    code += _le(_word(0x0, 0, start & 0xFF))  # JMP start

    check_md = start + len(code)
    # patch JMP_NZ to check_md
    code[jmp_nz_md_at : jmp_nz_md_at + 2] = _le(_word(0x2, 0, check_md & 0xFF))

    code += _le(_word(0x9, 0, 3))  # MOV X, ISR
    code += _le(_word(0xA, 0x3, 0x10))  # XOR X, 0x10
    jmp_nz_loop_at = len(code)
    code += _le(_word(0x2, 0, 0))  # JMP_NZ start (not md)
    code += _far_ld(MB_MD_COUNT)
    code += _le(_word(0xA, 0, 1))
    code += _far_st(MB_MD_COUNT)
    # After ADD, X is md_count — echo into book[0] for visibility
    code += _far_st(OFF_BOOK)
    back = start + len(code)
    code += _le(_word(0x0, 0, start & 0xFF))
    code[jmp_nz_loop_at : jmp_nz_loop_at + 2] = _le(_word(0x2, 0, start & 0xFF))
    assert back + 2 == start + len(code)
    return bytes(code)


def _emit_e1_halt() -> bytes:
    return HALT_LE


def _emit_e2_halt() -> bytes:
    return HALT_LE


def _emit_put_bit_fast(bit: int) -> bytes:
    """SET X,bit; MOV OSR,X; PM_PUT — no PM_TICK (keeps arbiter free for E0 RX)."""
    return (
        _le(_word(0x8, 0, bit & 1))
        + _le(_word(0x9, 2, 0))
        + _le(_word(0xC, 3, 0))
    )


def _emit_e3_ack_tx(pc: int) -> bytes:
    """Poll ACK_FLAG with a short software delay; on set, fast bit-bang 0xA0.

    No PM_TICK anywhere: holding PM across bit_tick blocks E0's PM_WAIT LEVEL0
    and drops the next UART start bit. TX edges are bursty; cocotb checks
    order_count + ACK_FLAG cleared.
    """
    code = bytearray()
    start = pc
    code += _far_ld(MB_ACK_FLAG)
    code += _le(_word(0xA, 0, 0))  # ADD X,0 → Z
    jmp_nz_send_at = len(code)
    code += _le(_word(0x2, 0, 0))  # JMP_NZ send
    code += _le(_word(0x8, 1, 8))  # SET Y, 8
    delay = start + len(code)
    code += _le(_word(0xA, 0x5, 1))  # SUB Y, 1
    code += _le(_word(0x2, 0, delay & 0xFF))
    code += _le(_word(0x0, 0, start & 0xFF))

    send = start + len(code)
    code[jmp_nz_send_at : jmp_nz_send_at + 2] = _le(_word(0x2, 0, send & 0xFF))
    code += _le(_word(0x8, 0, 0))
    code += _far_st(MB_ACK_FLAG)
    for bit in (1, 0, 1, 0, 0, 0, 0, 0):
        code += _emit_put_bit_fast(bit)
    code += _le(_word(0x0, 0, start & 0xFF))
    if start + len(code) > 256:
        raise RuntimeError(f"E3 near-JMP overflow: ends at {start + len(code)}")
    return bytes(code)


def build_market_order_image(spec: dict) -> tuple[bytearray, dict]:
    """Map-sized image: E0 MD sample → E2 book/ack mailbox → E3 TX."""
    length = IMAGE_DEPTH_MARKET
    image = bytearray(length)
    baud, div, oversample = _fill_timing_pinchan(image, spec)

    # Entry points (near JMP targets must stay in 0x00..0xFF).
    # E0 byte-stream @0x40; E3 ack TX packed after E0; E1/E2 HALT after E3.
    e0_pc = 0x40
    e0 = _emit_e0_byte_stream(e0_pc)
    e3_pc = (e0_pc + len(e0) + 1) & ~1  # word-align after E0
    e3 = _emit_e3_ack_tx(e3_pc)
    e1_pc = (e3_pc + len(e3) + 1) & ~1
    e2_pc = e1_pc + 2
    if e2_pc + 2 > 0x100:
        raise RuntimeError(
            f"engine code past near-JMP page: E2 ends 0x{e2_pc + 2:x}"
        )
    engine_p = (0, 0, 0, 1)  # E0 RX, E3 TX; E1/E2 HALT reserved
    entry_pcs = [e0_pc, e1_pc, e2_pc, e3_pc]
    _write_descriptors(image, entry_pcs, engine_p)

    e1 = _emit_e1_halt()
    e2 = _emit_e2_halt()
    if e3_pc + len(e3) > OFF_CODE_END:
        raise RuntimeError(f"E3 code overflow into templates: {len(e3)}")
    image[e0_pc : e0_pc + len(e0)] = e0
    image[e1_pc : e1_pc + len(e1)] = e1
    image[e2_pc : e2_pc + len(e2)] = e2
    image[e3_pc : e3_pc + len(e3)] = e3

    # Templates @ 0x340 from recognized message type bytes
    beh = spec.get("4_higher_level_behaviour", {})
    msgs = beh.get("recognized_messages", [])
    for i, msg in enumerate(msgs[:32]):
        match = msg.get("match") or {}
        b0 = match.get("byte0", "0x00")
        try:
            image[OFF_TEMPLATES + i] = int(str(b0), 0) & 0xFF
        except ValueError:
            image[OFF_TEMPLATES + i] = 0

    # Symbol ids 0..7 @ 0x380
    for s in range(8):
        image[OFF_SYMBOLS + s * 16] = s

    # Check poly/init in template tail
    err = spec.get("3_error_detection", {})
    try:
        image[OFF_TEMPLATES + 60] = int(str(err.get("polynomial", "0x07")), 0) & 0xFF
        image[OFF_TEMPLATES + 61] = int(str(err.get("initial_value", "0x00")), 0) & 0xFF
    except ValueError:
        image[OFF_TEMPLATES + 60] = 0x07
        image[OFF_TEMPLATES + 61] = 0x00

    # Book / rings already zero-filled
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
            {"id": 0, "entry_pc": e0_pc, "channel_P": 0, "op_at_entry": "BYTE_STREAM"},
            {"id": 1, "entry_pc": e1_pc, "channel_P": 0, "op_at_entry": "HALT"},
            {"id": 2, "entry_pc": e2_pc, "channel_P": 0, "op_at_entry": "HALT"},
            {"id": 3, "entry_pc": e3_pc, "channel_P": 1, "op_at_entry": "ACK_TX_A0"},
        ],
        "notes": [
            "byte stream on BIT_TICK: 0x20 increments order_count@0x3C8 and queues ack 0xA0",
            "0x10 increments md_count@0x3C9; E3 bit-bangs ack on wire_tx",
            "map: protocols/MARKET_ORDER_MAP.md",
        ],
    }
    return image, section_map


def is_market_order(spec: dict) -> bool:
    proto = str(spec.get("protocol", "")).lower()
    if proto.startswith("market_order"):
        return True
    roles = spec.get("engine_roles") or {}
    return "market_data_reader" in roles.values()


def build_image(spec: dict) -> tuple[bytearray, dict]:
    if is_market_order(spec):
        return build_market_order_image(spec)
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
    assert img2[OFF_TEMPLATES] == 0x10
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
