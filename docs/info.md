<!---

This file is used to generate your project datasheet. Please fill in the information below and delete any unused
sections.

You can also include images in this folder and reference them in the markdown. Each image must be less than
512 kb in size, and the combined size of all images must be less than 1 MB.
-->

## How it works

Reprogrammable wire-protocol emulator for the Jane Street Tiny Tapeout competition.

Host-loaded shared machine-code image (JSON → compiler → `.bin`). On-chip: Loader, Shared Memory (512 B), and (next) Timing unit, pin managers, and N=4 PIO-class engines. See `docs/DESIGN.md`.

Current RTL: top `tt_um_bishamsingh_proto_emu` with Loader + Shared Memory and LOAD pin handshake.

## How to test

1. RTL: `cd test && make -B` — load a valid image (see `test/test.py`) and check `run_ready`; bad magic yields `load_err`.
2. LOAD pins: `ui[0]=load_req`, `ui[1]=load_done`, `ui[2]=load_stb`, `uio[7:0]=load_data`; status on `uo[3:0]`.

## External hardware

Host can drive the LOAD parallel byte + handshake. Wire RX/TX (`ui[7]` / `uo[7]`) reserved for engines.
