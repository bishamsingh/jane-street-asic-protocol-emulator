# jane-street-asic-protocol-emulator

Reprogrammable wire-protocol emulator ASIC for the Jane Street Tiny Tapeout competition (IHP CMOS5L, target 8×4 tile). Dual UART/FIFO front-end, compact protocol image, order-execution engine.

Built on the [Tiny Tapeout IHP Verilog template](https://github.com/TinyTapeout/ttihp-verilog-template) (`cmos5l`).

## Docs

- [DESIGN.md](DESIGN.md) — architecture and implementation status
- [SETUP.md](SETUP.md) — local Mac tooling (Python/uv, LibreLane, Colima, PDK, KLayout)
- [memory.md](memory.md) — short project memory / hand-off notes
- [docs/info.md](docs/info.md) — Tiny Tapeout datasheet text

## Current RTL snapshot

- `src/project.v` — Tiny Tapeout top with host-loadable RAM + GPIO MMIO
- `src/vendor/picorv32.v` — YosysHQ PicoRV32 (soft-CPU exploration)
- `info.yaml` — project metadata (tiles currently `8x2` while soft CPU lands)
- `test/` — cocotb + iverilog (`cd test && make -B`)

## Tiny Tapeout

- [FAQ](https://tinytapeout.com/faq/)
- [Local hardening](https://tinytapeout.com/guides/local-hardening/)
- GitHub Actions in this repo build GDS via LibreLane when configured
