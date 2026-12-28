<!---

This file is used to generate your project datasheet. Please fill in the information below and delete any unused
sections.

You can also include images in this folder and reference them in the markdown. Each image must be less than
512 kb in size, and the combined size of all images must be less than 1 MB.
-->

## How it works

A YosysHQ **PicoRV32** RV32I core (configured as a smaller 16-register variant) with:

- **256 bytes** of on-chip RAM (64 × 32-bit words) for instructions and data
- **Host program load** after reset (volatile SRAM; required for the competition)
- Memory-mapped **GPIO** at `0x80000000` (out) and `0x80000004` (in)

### Host load pins

| Pin | Name | Function |
|-----|------|----------|
| `ui_in[0]` | PROG_EN | Hold CPU in reset; enable host writes |
| `ui_in[1]` | PROG_WR | Rising edge writes one program byte from `uio_in` |
| `ui_in[2]` | PROG_RST | Clear byte load address to 0 |
| `uio_in[7:0]` | PROG_DATA | Little-endian program bytes |

Clear `PROG_EN` to run from address `0`.

### Memory map

| Address | Access | Meaning |
|---------|--------|---------|
| `0x00000000`–`0x000000FF` | R/W | Program / data RAM |
| `0x80000000` | R/W | GPIO output → `uo_out` |
| `0x80000004` | R | `{uio_in, ui_in}` |

## How to test

1. Assert reset, set `PROG_EN`, pulse `PROG_RST`.
2. Stream a little-endian RV32 program with `PROG_WR` + `uio_in`.
3. Clear `PROG_EN`; observe `uo_out` under software control.
4. RTL: `cd test && make -B` (loads a GPIO counter demo in cocotb).

## External hardware

None required for the GPIO counter demo. Later: UART PMOD on chosen pins for protocol work.
