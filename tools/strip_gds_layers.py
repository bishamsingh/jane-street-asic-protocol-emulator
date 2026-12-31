#!/usr/bin/env python3
"""Remove Tiny Tapeout-illegal GDS layers (default: Sky130 prBoundary 235/4).

IHP CMOS5L uses prBoundary at 189/4. The IHP 2048x32 SRAM delay cell still
carries a leftover (235,4) shape that fails TT precheck layer check.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import gdstk

DEFAULT_LAYERS = [(235, 4)]


def strip(path_in: Path, path_out: Path, layers: list[tuple[int, int]]) -> int:
    lib = gdstk.read_gds(str(path_in))
    before = 0
    for cell in lib.cells:
        before += sum(
            1
            for p in cell.polygons
            if (p.layer, p.datatype) in layers
        )
        before += sum(
            1
            for lab in cell.labels
            if (lab.layer, lab.texttype) in layers
        )
        cell.filter(layers, True)
    path_out.parent.mkdir(parents=True, exist_ok=True)
    lib.write_gds(str(path_out))
    return before


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input_gds", type=Path)
    ap.add_argument("output_gds", type=Path)
    ap.add_argument(
        "--layer",
        action="append",
        default=[],
        help="layer/datatype to strip, e.g. 235/4 (repeatable)",
    )
    args = ap.parse_args()
    layers = DEFAULT_LAYERS
    if args.layer:
        layers = []
        for s in args.layer:
            a, b = s.split("/", 1)
            layers.append((int(a), int(b)))
    n = strip(args.input_gds, args.output_gds, layers)
    print(f"stripped {n} shape(s) {layers} -> {args.output_gds}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
