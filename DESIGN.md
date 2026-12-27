# Jane Street Protocol Emulator ASIC — Design Document

**Platform:** Tiny Tapeout IHP SG13CMOS5L, 8×4 tile  
**Goal:** Reprogrammable wire-protocol emulator. Fixed silicon + host-loaded binary image in SRAM.

## Architecture

- Hard-wired Verilog: pin interface, dual front-ends (UART + FIFO), CRC unit, small sequencer/interpreter, parallel order-book matcher, loader.
- Loadable image (produced from JSON by Python compiler) configures timing, framing, CRC, message match/action tables, and selects active front-end.
- After reset the loader streams the image into SRAM; then the engine runs.

## Dual Front-End
- **UART:** baud generator, start/stop bit framing, sampling at midpoint.
- **FIFO / synchronous parallel:** 8-bit data + valid/strobe.
- Interface type field in the image selects which front-end is active. Both produce/consume the same internal byte stream.

## Order-Execution Payload
Incoming (both front-ends):
- Market-data updates (symbol, price)
- Order commands (create / modify / cancel)

On-chip:
- Small SRAM order book (resting limits)
- Last-price register
- Parallel comparator bank (one slice per order slot) — constant-latency match
- Hardware CAS with version tag on each slot to resolve concurrent cancel vs fill races

Output: execution report when a limit condition is met.

## Protocol Image
JSON (human source) → Python compiler → compact binary.
Example layers:
1. Physical/timing (baud or strobe parameters)
2. Framing
3. Error detection (CRC polynomial, placement)
4. Higher-level behaviour (match rules, response templates, state transitions)

Same skeleton can later host other protocols (CAN, SPI, tiny inference) by changing only the loaded image.

## Next Implementation Steps
1. Tiny Tapeout template + loader state machine.
2. UART and FIFO front-ends sharing a byte stream.
3. Order-book SRAM + parallel comparators + CAS.
4. Cocotb tests generated from the same JSON (stimulus + expected executions + latency measurement).

## Area Notes
Logic (front-ends, CRC, matcher, sequencer) expected to fit comfortably. Order-book size is the main SRAM consumer; start small (16–32 slots).
