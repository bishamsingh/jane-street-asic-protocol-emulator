# jane-street-asic-protocol-emulator

Reprogrammable wire-protocol emulator ASIC for the Jane Street Tiny Tapeout competition (IHP CMOS5L, target 8×4 tile). Layered JSON → host compiler → one shared image; on-chip loader, timing unit, pin managers, and 3–5 PIO-class engines.

Built on the [Tiny Tapeout IHP Verilog template](https://github.com/TinyTapeout/ttihp-verilog-template) (`cmos5l`).

## Docs

- [DESIGN.md](docs/DESIGN.md) — architecture, ISA, interfaces, and PR plan
- [SETUP.md](SETUP.md) — local Mac tooling (Python/uv, LibreLane, Colima, PDK, KLayout)
- [memory.md](memory.md) — short project memory / hand-off notes
- [docs/info.md](docs/info.md) — Tiny Tapeout datasheet text

## Current RTL

- `src/project.v` — skeleton Tiny Tapeout top (idle outputs) until loader / front-ends land
- `info.yaml` — project metadata (tiles `1x1` while skeleton)
- `test/` — cocotb + iverilog (`cd test && make -B`)

## Tiny Tapeout

- [FAQ](https://tinytapeout.com/faq/)
- [Local hardening](https://tinytapeout.com/guides/local-hardening/)
- GitHub Actions in this repo build GDS via LibreLane when configured
