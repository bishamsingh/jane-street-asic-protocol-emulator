#!/usr/bin/env python3
"""
Minimal JSON → compact binary compiler for the protocol image.
This is a sketch that emits the illustrative layout discussed in the design.
"""

import json
import sys
from pathlib import Path

def compile_protocol(json_path: str, out_path: str) -> None:
    with open(json_path) as f:
        spec = json.load(f)

    # Very small illustrative packing (not a full production compiler)
    image = bytearray()
    image += b'\x01\x00'                    # magic + version
    # baud divisor placeholder
    image += (0x00C2).to_bytes(2, 'little')
    image.append(spec["1_physical_timing"].get("data_bits", 8))
    image.append(0 if spec["1_physical_timing"].get("parity") == "none" else 1)
    image.append(spec["1_physical_timing"].get("stop_bits", 1))
    image.append(spec["1_physical_timing"].get("sample_point_percent", 50))
    image.append(spec["1_physical_timing"].get("inter_frame_gap_bit_times", 2))
    image.append(1)  # framing type
    image.append(spec["2_framing"].get("fixed_payload_bytes", 8))
    image.append(8)  # CRC-8
    image.append(0x07)
    image.append(0x00)
    image.append(1)  # placement
    msgs = spec["4_higher_level_behaviour"]["recognized_messages"]
    image.append(len(msgs))

    # Simplified message table (real compiler would pack match/extract/response fully)
    for m in msgs:
        # placeholder packing
        image += b'\x00\x00'

    Path(out_path).write_bytes(image)
    print(f"Wrote {len(image)} bytes to {out_path}")

if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("Usage: json_to_binary.py <input.json> <output.bin>")
        sys.exit(1)
    compile_protocol(sys.argv[1], sys.argv[2])
