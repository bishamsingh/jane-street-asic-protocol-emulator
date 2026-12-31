# Project Memory — Jane Street Protocol Emulator ASIC

**Last updated:** 2026-12-30

## Core Goal
Reprogrammable wire-protocol emulator on Tiny Tapeout IHP **8×4**.
Layered **JSON** → host **Compiler** → **one shared machine-code image** → **Loader** → **Shared Memory**.
Fabric: **Timing unit** + **pin manager(s)** + **N = 3…5** identical PIO-class **engines**.

## Design doc
- Canonical: [`docs/DESIGN.md`](docs/DESIGN.md) — architecture + ISA.
- Do **not** put application payload names in DESIGN (keep DESIGN abstract).

## Internal target payload (not in DESIGN.md)
Design ISA / Memory / engines so we can later implement:
- market-data and command/event **reader**
- resting **book**
- **matcher**

Use shared tables (`LD_TBL`), multi-engine split (RX / parse / check / respond), scratch in shared Memory, and parallel engines. Do not hard-wire book/matcher RTL until that phase; do not name these in `docs/DESIGN.md`.

## ISA (summary)
16-bit ops; regs X,Y + OSR/ISR; PM_* via pin managers; Timing ticks; IRQ between engines; optional `CRC8`. Soft CPU rejected.

## Status
- Repo: `bishamsingh/jane-street-asic-protocol-emulator`; top `tt_um_bishamsingh_proto_emu` with Loader + **8192 B** Shared Memory (IHP 1P SRAM).
- DESIGN rewritten to Loader + shared image + pin managers + Timing + N engines + ISA.
- DESIGN locks: ISA encodings, pin channels, N=4 / MEM=8192 B (SRAM), CRC8 keep, JSON→image map; compiler owns layout.
- RTL: Loader + Memory + Timing + pin manager + **engines ×4** (ISA) + mem/pm arbiters.
- Compiler: production `tools/json_to_binary.py` + golden `protocols/uart_request_response/uart_request_response.bin`.
- Protocol JSON set: UART, SPI, I2C (starters) + USB LS / 10M Ethernet (stretch stubs).
- Internal payload: `market_order_toy` compiler emit (3328 B) — E0 MD reader, E2 book bridge, E3 ack TX; E1 HALT.
- Cocotb: load + golden + all bins + market_order I/O + RX/TX loopback — pass.

## Constraints
~32k cells; all digital; volatile Memory; 50 MHz `clk`; no PLL.
