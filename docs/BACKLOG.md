# Backlog

Tracked work beyond the current green UART / SPI / market-order path.

## Planned

- [ ] **Ethernet Option D — MII @ 10 Mb/s + external PHY**  
  Chip-side digital MII (nibble RX/TX at 2.5 MHz clocks); PHY/magnetics off-chip or cocotb model.  
  Likely: `pin_manager` CH6/CH7 (+ RUN-time `uio`), `tools/lib_eth.py`, replace stub `"default_action": "drop"`, cocotb PHY E2E.  
  Prefer general I/O fabric (composites + `uio` in RUN) so other protocols gain flexibility.  
  Harden/GDS refresh ~1–2 h when ready — not required for day-to-day RTL sim.

## Later / open

- [ ] I²C wire slave (flesh `lib_i2c` beyond `skeleton`)
- [ ] USB low-speed stretch (beyond authoring stub)
- [ ] Richer JSON → ISA compiler (general layer emission)
- [ ] Contest submission write-up / demo materials
