# Project Memory — Jane Street Protocol Emulator ASIC

**Last updated:** 2026-12-27

## Core Goal
Reprogrammable wire-protocol emulator on Tiny Tapeout IHP 8×4 tile.
Fixed Verilog (loader + front-ends + small sequencer/interpreter + hardware assists) + loadable compact binary image in SRAM.

## Key Architecture Decisions
- Dual front-end: UART and FIFO/synchronous parallel (selected by field in loaded image).
- Four-layer protocol model: 1) Physical/Timing 2) Framing 3) Error Detection (CRC) 4) Higher-level behaviour.
- JSON as human-editable source → Python compiler → dense binary image loaded after reset.
- Target payload: order-execution engine (market data updates + create/modify/cancel limit orders → execution reports on match).
- Parallel comparator bank for resting orders (constant-latency match).
- Hardware CAS (compare-and-swap with version tag) on order slots to handle concurrent cancel vs fill.
- General-purpose sequencer preferred over five hard-wired engines so additional protocols (CAN, SPI, inference toy) are just different images.
- Soft CPU (PicoRV32) was explored for bring-up only and will **not** be used in the tapeout design.

## Status
- Repo: bishamsingh/jane-street-asic-protocol-emulator (private); Tiny Tapeout `cmos5l` template + local tooling in place.
- DESIGN.md / memory.md / SETUP.md are the hand-off and setup artifacts.
- RTL is a skeleton `tt_um_example` top (idle outputs); PicoRV32 vendor tree removed.
- Next: implement loader + dual front-end skeleton, order-book SRAM + parallel matcher, cocotb tests driven from the same JSON.

## Constraints
- ~32k logic cells budget for 8×4.
- All digital pins; host loads program after every reset (SRAM is volatile).
