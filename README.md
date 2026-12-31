# jane-street-asic-protocol-emulator

Reprogrammable wire-protocol emulator ASIC for the Jane Street Tiny Tapeout competition (IHP CMOS5L, target 8×4 tile). Layered JSON → host compiler → one shared image; on-chip loader, timing unit, pin managers, and 3–5 PIO-class engines.

Built on the [Tiny Tapeout IHP Verilog template](https://github.com/TinyTapeout/ttihp-verilog-template) (`cmos5l`).

## Docs

- [DESIGN.md](docs/DESIGN.md) — architecture, ISA, interfaces, and PR plan
- [SETUP.md](SETUP.md) — local Mac tooling (Python/uv, LibreLane, Colima, PDK, KLayout)
- [memory.md](memory.md) — short project memory / hand-off notes
- [docs/info.md](docs/info.md) — Tiny Tapeout datasheet text

## Current RTL

- `src/project.v` — top `tt_um_bishamsingh_proto_emu` (Loader, Timing, pin managers CH0–7, N=4 engines, shared memory)
- `info.yaml` — project metadata (tiles `8x4`)
- `protocols/` + `tools/json_to_binary.py` — JSON → shared image
  - `uart_request_response` — Jane Street starter (worked example)
  - `spi_request_response`, `i2c_request_response` — starter set
  - `usb_low_speed_stub`, `ethernet_10mbit_stub` — stretch stubs (authoring only; compiler still emits bring-up demo image)
  - `market_order_toy` — compiler **emits** MD→mailbox→book→TX pipeline (`MARKET_ORDER_MAP.md`); E1 order reader still HALT
- `test/` — cocotb + iverilog (`cd test && make -B`): LOAD, protocol bins, and `test_io_rx_tx_loopback` (drive `ui_in[7]` / observe `uo_out[7]`)

## Tiny Tapeout

- [FAQ](https://tinytapeout.com/faq/)
- [Local hardening](https://tinytapeout.com/guides/local-hardening/)
- GitHub Actions in this repo build GDS via LibreLane when configured
