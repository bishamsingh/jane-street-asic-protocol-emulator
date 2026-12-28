# Jane Street Protocol Emulator ASIC — Design Document

**Platform:** Tiny Tapeout IHP SG13CMOS5L, target **8×4** tile  
**Goal:** Reprogrammable wire-protocol emulator. Fixed silicon + host-loaded binary image in SRAM.  
**Deadline:** 18 January 2027  
**Repo:** [bishamsingh/jane-street-asic-protocol-emulator](https://github.com/bishamsingh/jane-street-asic-protocol-emulator)

## Architecture (target)

- Hard-wired Verilog: pin interface, dual front-ends (UART + FIFO), CRC unit, small sequencer/interpreter, parallel order-book matcher, loader.
- Loadable image (produced from JSON by Python compiler) configures timing, framing, CRC, message match/action tables, and selects active front-end.
- After reset the loader streams the image into SRAM; then the engine runs.

### Dual front-end

- **UART:** baud generator, start/stop bit framing, sampling at midpoint.
- **FIFO / synchronous parallel:** 8-bit data + valid/strobe.
- Interface type field in the image selects which front-end is active. Both produce/consume the same internal byte stream.

### Order-execution payload

Incoming (both front-ends):

- Market-data updates (symbol, price)
- Order commands (create / modify / cancel)

On-chip:

- Small SRAM order book (resting limits)
- Last-price register
- Parallel comparator bank (one slice per order slot) — constant-latency match
- Hardware CAS with version tag on each slot to resolve concurrent cancel vs fill races

Output: execution report when a limit condition is met.

### Protocol image

JSON (human source) → Python compiler → compact binary.

1. Physical/timing (baud or strobe parameters)
2. Framing
3. Error detection (CRC polynomial, placement)
4. Higher-level behaviour (match rules, response templates, state transitions)

Same skeleton can later host other protocols (CAN, SPI, tiny inference) by changing only the loaded image.

### Area notes

Logic (front-ends, CRC, matcher, sequencer) expected to fit comfortably. Order-book size is the main SRAM consumer; start small (16–32 slots). Budget ballpark: ~32k logic cells for 8×4.

### Soft CPU (not used)

PicoRV32 was pulled in briefly to explore host-loaded RAM and Tiny Tapeout bring-up. It is **not** part of the tapeout architecture; the programmable path is the compact sequencer + loaded image described above. Vendor RTL has been removed from this tree.

## Pin interface

| Pins | Direction | Notes |
|------|-----------|-------|
| 8 dedicated inputs | Input | `ui_in` |
| 8 dedicated outputs | Output | `uo_out` |
| 8 bidirectional | Bidirectional | `uio_in` / `uio_out` / `uio_oe` |
| Clock / Reset | Input | Dedicated pins |
| Power / Ground | — | Shuttle power grid |

All signal pins are digital.

## Implementation status (this workspace)

| Item | Status |
|------|--------|
| Template + `tt-support-tools` (`./tt/`, gitignored) | Done |
| Local Mac setup (uv CPython 3.12, LibreLane 3.1.0.dev3, Colima, PDK, KLayout) | Done — see [SETUP.md](SETUP.md) |
| Example / early harden (1×1) Antenna/LVS/DRC | Done (pre-skeleton) |
| Skeleton `src/project.v` (idle outputs) | Current |
| Dual UART/FIFO front-ends, loader, order-book matcher | Not started |
| Unique `top_module` (`tt_um_bishamsingh_…`) | Still `tt_um_example` |
| Grow tiles to `8x4` | Pending |

## Next implementation steps

1. Implement loader state machine + dual front-end skeleton sharing a byte stream.
2. Order-book SRAM + parallel comparators + CAS.
3. Cocotb tests generated from the same JSON (stimulus + expected executions + latency).
4. Rename `top_module`, set tiles to `8x4`, harden.

## Local remotes

- `origin` → `bishamsingh/jane-street-asic-protocol-emulator`
- `upstream` → `TinyTapeout/ttihp-verilog-template`
