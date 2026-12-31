#!/usr/bin/env python3
"""
JSON → shared machine-code image compiler (v1).

Emits a Loader-compatible image for src/image_loader.v:

  [0]=0x4A [1]=0x53   MAGIC "JS"
  [2] VERSION = 1
  [3] FLAGS
  [4] LENGTH_LO [5] LENGTH_HI   total image bytes LE (8..512)
  [6] HEADER_CRC8 over bytes [0..5]
  [7] N = engine count (4 for this assignment)

CRC-8: poly 0x07, init 0x00, no reflect, no xorout (same as Loader /
test/test.py crc8). Self-check: crc8(b'\\x4a\\x53\\x01\\x00\\x00\\x02') == 0x2F
(header bytes for VERSION=1 FLAGS=0 LENGTH=512).

Memory map (512 B preferred golden):
  0x000  32 B   header + engine descriptors
  0x020  32 B   timing + pinchan
  0x040 320 B   code (16-bit LE ops)
  0x180 128 B   tables / scratch (stub zeros in v1)

Engine descriptors at 0x08 + 4*i (i=0..3):
  entry_pc_lo, entry_pc_hi  — absolute byte address of first instruction
  channel_P                 — pin-manager channel 0..7
  pad                       — 0

Timing at 0x20 (8 B): uart_div LE16, oversample, sample_point_percent,
  data_bits, parity (0=none), stop_bits, inter_frame_gap_bit_times.
Pinchan at 0x28: 8 × 2-byte records (DESIGN Pin-channel table).

Behaviour / framing / check tables are stubbed to zeros in v1 (documented);
timing and pinchan are filled from JSON + DESIGN defaults.
VERSION is locked to 1 with the RTL Loader IMG_VERSION.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Locked with src/image_loader.v IMG_VERSION / NUM_ENGINES / DEPTH.
IMG_VERSION = 1
NUM_ENGINES = 4
IMAGE_DEPTH = 512
MAGIC = b"JS"

OFF_HEADER = 0x000
OFF_TIMING = 0x020
OFF_PINCHAN = 0x028
OFF_CODE = 0x040
OFF_TABLES = 0x180
SIZE_HEADER = 0x20
SIZE_TIMING_PIN = 0x20
SIZE_CODE = 0x140  # 320
SIZE_TABLES = 0x80  # 128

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
    "engine_roles",  # optional role labels for multi-engine images
    *REQUIRED_LAYERS,
}

# ISA: HALT = OP=7, A=0, B=0 → word 0x7000, LE bytes 0x00, 0x70
HALT_LE = bytes((0x00, 0x70))

# Bring-up demo on TX engine (P=1): SET X,1; MOV OSR,X; PM_PUT; HALT
# 0x8001, 0x9200, 0xC300, 0x7000 little-endian halfwords
DEMO_TX_HIGH_LE = bytes((0x01, 0x80, 0x00, 0x92, 0x00, 0xC3, 0x00, 0x70))

# Default engine roles → channel P (DESIGN).
ENGINE_P = (0, 0, 0, 1)  # E0 RX CH0, E1 frame, E2 check, E3 TX CH1

CLK_HZ_DEFAULT = 50_000_000
BAUD_DEFAULT = 115_200
UART_DIV_DEFAULT = 434  # 50e6 / 115200
OVERSAMPLE_DEFAULT = 16


def crc8(data: bytes, poly: int = 0x07, init: int = 0x00) -> int:
    """CRC-8: poly 0x07, init 0x00, MSB-first, no reflect, no xorout."""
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
    """DESIGN default map: CH0 ui[7] in, CH1 uo[7] out, CH2 uio bidir,
    CH3 ui[0:2] load ctl, CH4 uo[0:3] status, CH5–7 unbound.
    """
    # dir: 00=in 01=out 10=bidir 11=unbound
    # tt_group: 00=UI 01=UO 10=UIO
    rows = [
        # CH0: ui[7] in, idle sample, sync on tick (UART RX)
        (_pinchan_byte0(0b00, 0b00, 7, 0), _pinchan_byte1(idle_level, 1)),
        # CH1: uo[7] out, idle drive, sync on tick (UART TX)
        (_pinchan_byte0(0b01, 0b01, 7, 0), _pinchan_byte1(idle_level, 1)),
        # CH2: uio[7:0] bidir 8-bit LOAD bus
        (_pinchan_byte0(0b10, 0b10, 0, 1), _pinchan_byte1(0, 0)),
        # CH3: ui[0] start of load_req/done/stb pack
        (_pinchan_byte0(0b00, 0b00, 0, 0), _pinchan_byte1(0, 0)),
        # CH4: uo[0] start of status pack
        (_pinchan_byte0(0b01, 0b01, 0, 0), _pinchan_byte1(0, 0)),
        # CH5–7 unbound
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
    """Return warnings. Raises SystemExit on hard errors."""
    warnings: list[str] = []
    if not isinstance(spec, dict):
        print("error: JSON root must be an object", file=sys.stderr)
        sys.exit(2)

    for key in spec:
        if key not in KNOWN_TOP_KEYS:
            # Unknown layer-shaped keys are hard errors; other unknowns warn.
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


def build_image(spec: dict) -> tuple[bytearray, dict]:
    """Compile spec into a 512-byte v1 image and a section map dict."""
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

    flags = 0  # v1: reserved
    iface = str(spec.get("interface_type", "uart")).lower()
    if iface not in ("uart", "fifo", ""):
        # Still emit; warn path handled by caller if desired.
        pass

    image = bytearray(IMAGE_DEPTH)

    # --- engine descriptors @ 0x08 ---
    # E0–E2: HALT stubs. E3 (TX): bring-up demo drives wire_tx high via PM_PUT.
    entry_pcs = [
        OFF_CODE + 0,   # E0 HALT
        OFF_CODE + 2,   # E1 HALT
        OFF_CODE + 4,   # E2 HALT
        OFF_CODE + 6,   # E3 demo (8 B) then falls into its HALT
    ]
    for i in range(NUM_ENGINES):
        entry = entry_pcs[i]
        base = 8 + 4 * i
        image[base] = entry & 0xFF
        image[base + 1] = (entry >> 8) & 0xFF
        image[base + 2] = ENGINE_P[i] & 0xFF
        image[base + 3] = 0  # pad

    # --- timing @ 0x20 (8 B) ---
    image[OFF_TIMING] = div & 0xFF
    image[OFF_TIMING + 1] = (div >> 8) & 0xFF
    image[OFF_TIMING + 2] = oversample & 0xFF
    image[OFF_TIMING + 3] = sample_pct & 0xFF
    image[OFF_TIMING + 4] = data_bits & 0xFF
    image[OFF_TIMING + 5] = parity & 0xFF
    image[OFF_TIMING + 6] = stop_bits & 0xFF
    image[OFF_TIMING + 7] = gap & 0xFF

    # --- pinchan @ 0x28 (16 B) ---
    pinchan = default_pinchan(idle_level=idle)
    image[OFF_PINCHAN : OFF_PINCHAN + 16] = pinchan

    # --- code @ 0x40 ---
    image[entry_pcs[0] : entry_pcs[0] + 2] = HALT_LE
    image[entry_pcs[1] : entry_pcs[1] + 2] = HALT_LE
    image[entry_pcs[2] : entry_pcs[2] + 2] = HALT_LE
    image[entry_pcs[3] : entry_pcs[3] + len(DEMO_TX_HIGH_LE)] = DEMO_TX_HIGH_LE

    # --- tables @ 0x180: stub zeros; stash layer-3 poly/init as diagnostic ---
    err = spec.get("3_error_detection", {})
    poly = err.get("polynomial", "0x07")
    init = err.get("initial_value", "0x00")
    try:
        poly_v = int(str(poly), 0) & 0xFF
        init_v = int(str(init), 0) & 0xFF
    except ValueError:
        poly_v, init_v = 0x07, 0x00
    # Tiny check-table stub: [method_tag=1 crc8][poly][init][placement=1]
    image[OFF_TABLES] = 1
    image[OFF_TABLES + 1] = poly_v
    image[OFF_TABLES + 2] = init_v
    image[OFF_TABLES + 3] = 1
    # Framing length hint (fixed_payload_bytes) if present
    framing = spec.get("2_framing", {})
    if "fixed_payload_bytes" in framing:
        image[OFF_TABLES + 4] = int(framing["fixed_payload_bytes"]) & 0xFF

    # --- header bytes 0..7 (LENGTH = full image; CRC over [0..5]) ---
    length = IMAGE_DEPTH
    image[0] = MAGIC[0]
    image[1] = MAGIC[1]
    image[2] = IMG_VERSION
    image[3] = flags
    image[4] = length & 0xFF
    image[5] = (length >> 8) & 0xFF
    image[6] = crc8(bytes(image[0:6]))
    image[7] = NUM_ENGINES

    section_map = {
        "length": length,
        "version": IMG_VERSION,
        "flags": flags,
        "n": NUM_ENGINES,
        "header_crc8": image[6],
        "uart_div": div,
        "baud": baud,
        "oversample": oversample,
        "sections": [
            {"name": "header+engines", "offset": OFF_HEADER, "size": SIZE_HEADER},
            {"name": "timing", "offset": OFF_TIMING, "size": 8},
            {"name": "pinchan", "offset": OFF_PINCHAN, "size": 16},
            {"name": "timing+pinchan region", "offset": OFF_TIMING, "size": SIZE_TIMING_PIN},
            {"name": "code", "offset": OFF_CODE, "size": SIZE_CODE},
            {"name": "tables/scratch", "offset": OFF_TABLES, "size": SIZE_TABLES},
        ],
        "engines": [
            {
                "id": i,
                "entry_pc": entry_pcs[i],
                "channel_P": ENGINE_P[i],
                "op_at_entry": "DEMO_TX_HIGH" if i == 3 else "HALT",
            }
            for i in range(NUM_ENGINES)
        ],
        "notes": [
            "v1 behaviour/match/response tables stubbed (zeros + tiny check header)",
            "E0–E2 HALT; E3 bring-up demo: SET/MOV/PM_PUT drives wire_tx (uo[7]) high",
        ],
    }
    return image, section_map


def print_map(section_map: dict) -> None:
    print(f"image length = {section_map['length']} bytes")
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
        print(f"  {s['name']:24s}  offset=0x{s['offset']:03X}  size={s['size']}")
    print("engines:")
    for e in section_map["engines"]:
        print(
            f"  E{e['id']}: entry_pc=0x{e['entry_pc']:03X}  "
            f"P={e['channel_P']}  @{e['op_at_entry']}"
        )
    for note in section_map.get("notes", []):
        print(f"note: {note}")


def self_check() -> None:
    """Tiny CRC / header unit check (also runnable via --self-check)."""
    # Documented vector from module docstring.
    assert crc8(bytes([0x4A, 0x53, 0x01, 0x00, 0x00, 0x02])) == 0x2F
    # Minimal Loader-valid header: length=8, N=4.
    hdr = bytearray(8)
    hdr[0], hdr[1], hdr[2], hdr[3] = 0x4A, 0x53, 1, 0
    hdr[4], hdr[5] = 8, 0
    hdr[6] = crc8(bytes(hdr[0:6]))
    hdr[7] = 4
    assert hdr[0:2] == b"JS"
    assert hdr[2] == 1
    assert hdr[7] == 4
    assert hdr[6] == crc8(bytes(hdr[0:6]))
    # Round-trip compile of empty-ish required layers.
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
    assert img[2] == 1
    assert img[7] == 4
    assert (img[4] | (img[5] << 8)) == 512
    assert img[6] == crc8(bytes(img[0:6]))
    assert img[0x40:0x42] == HALT_LE
    print("self-check OK")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compile protocol JSON to a v1 shared machine-code image."
    )
    parser.add_argument("input_json", nargs="?", help="protocol JSON path")
    parser.add_argument("output_bin", nargs="?", help="output .bin path")
    parser.add_argument(
        "--map",
        action="store_true",
        help="print section offsets / sizes / entry points to stdout",
    )
    parser.add_argument(
        "--self-check",
        action="store_true",
        help="run CRC/header unit checks and exit",
    )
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
