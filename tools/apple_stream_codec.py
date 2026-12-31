#!/usr/bin/env python3
"""Text ↔ wire bytes for the apple trigger/match demo.

Wire frames (each byte is UART-framed by cocotb):
  TRIGGER: 0x30, sym, side, px, qty     side: 0=BUY 1=SELL
  SELL/ASK: 0x22, sym, side, px, qty    match when armed & sym match & px<=trig & qty>=trig
  ORDER NEW (non-sell): 0x20, sym, side, px, qty  (counted only; no match)
  MD tick: 0x10, sym, side, px, qty

Symbol "apple" → id 1.
TX from chip: ASCII template "BUY 100 APPLE 120\\n"
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

SYM = {"apple": 1}
SYM_NAME = {1: "APPLE"}
SIDE = {"BUY": 0, "SELL": 1, "ASK": 1, "BID": 0}

TYPE_TRIGGER = 0x30
TYPE_SELL = 0x22  # sell or ask (match candidate)
TYPE_ORDER = 0x20
TYPE_MD = 0x10

TX_TEXT = "BUY 100 APPLE 120\n"
TX_BYTES = TX_TEXT.encode("ascii")

_LINE = re.compile(
    r"^(?P<kind>TRIGGER|ORDER\s+NEW|ASK|MD)\s+"
    r"(?P<side>BUY|SELL)?\s*"
    r"(?P<sym>\w+)\s+"
    r"(?:px=(?P<px>\d+)\s+)?(?:qty=(?P<qty>\d+)\s*)?"
    r"(?:client=(?P<client>\d+)?\s*)?$",
    re.IGNORECASE,
)


def parse_line(line: str) -> dict | None:
    s = line.split("#", 1)[0].strip()
    if not s:
        return None
    # Normalize "ORDER NEW apple SELL px=..." 
    s = re.sub(r"^ORDER\s+NEW\s+", "ORDER NEW ", s, flags=re.I)
    m = re.match(
        r"^(TRIGGER)\s+(BUY|SELL)\s+(\w+)\s+qty=(\d+)\s+px=(\d+)\s*$",
        s,
        re.I,
    )
    if m:
        return {
            "kind": "TRIGGER",
            "side": m.group(2).upper(),
            "sym": m.group(3).lower(),
            "qty": int(m.group(4)),
            "px": int(m.group(5)),
        }
    m = re.match(
        r"^(ORDER\s+NEW)\s+(\w+)\s+(BUY|SELL)\s+px=(\d+)\s+qty=(\d+)",
        s,
        re.I,
    )
    if m:
        return {
            "kind": "ORDER",
            "sym": m.group(2).lower(),
            "side": m.group(3).upper(),
            "px": int(m.group(4)),
            "qty": int(m.group(5)),
        }
    m = re.match(
        r"^(ASK)\s+(\w+)\s+px=(\d+)\s+qty=(\d+)",
        s,
        re.I,
    )
    if m:
        return {
            "kind": "ASK",
            "sym": m.group(2).lower(),
            "side": "SELL",
            "px": int(m.group(3)),
            "qty": int(m.group(4)),
        }
    raise ValueError(f"unrecognized stream line: {line!r}")


def encode_line(rec: dict) -> bytes:
    sym = SYM.get(rec["sym"])
    if sym is None:
        raise ValueError(f"unknown symbol {rec['sym']!r}")
    px = rec["px"] & 0xFF
    qty = rec["qty"] & 0xFF
    kind = rec["kind"]
    if kind == "TRIGGER":
        # 0x30 — chip arms fixed demo (apple / 100 @ 120)
        return bytes([TYPE_TRIGGER])
    if kind == "ASK" or (kind == "ORDER" and rec["side"] == "SELL"):
        # 0x22 px qty — chip matches px<=120 && qty>=100 when armed
        return bytes([TYPE_SELL, px, qty])
    if kind == "ORDER":
        return bytes([TYPE_ORDER])
    if kind == "MD":
        return bytes([TYPE_MD])
    raise ValueError(rec)


def encode_file(path: Path) -> bytes:
    out = bytearray()
    for line in path.read_text().splitlines():
        rec = parse_line(line)
        if rec is None:
            continue
        out.extend(encode_line(rec))
    return bytes(out)


def decode_tx_ascii(data: bytes) -> str:
    """Take captured TX bytes; return text up to newline."""
    try:
        text = data.decode("ascii", errors="replace")
    except Exception:
        text = ""
    if "\n" in text:
        text = text.split("\n", 1)[0] + "\n"
    return text


def reference_match(path: Path) -> str | None:
    """Host golden: arm on TRIGGER BUY; fire on sell/ask px<= and qty>=."""
    armed = None
    for line in path.read_text().splitlines():
        rec = parse_line(line)
        if rec is None:
            continue
        if rec["kind"] == "TRIGGER" and rec["side"] == "BUY":
            armed = rec
            continue
        if armed is None:
            continue
        if rec["kind"] in ("ASK",) or (
            rec["kind"] == "ORDER" and rec["side"] == "SELL"
        ):
            if (
                rec["sym"] == armed["sym"]
                and rec["px"] <= armed["px"]
                and rec["qty"] >= armed["qty"]
            ):
                return (
                    f"BUY {armed['qty']} {armed['sym'].upper()} {armed['px']}\n"
                )
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("path", type=Path)
    ap.add_argument("--hex", action="store_true")
    args = ap.parse_args()
    raw = encode_file(args.path)
    if args.hex:
        print(raw.hex(" "))
    else:
        print(f"{len(raw)} bytes: {list(raw)}")
    print("reference:", repr(reference_match(args.path)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
