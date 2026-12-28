<!---

This file is used to generate your project datasheet. Please fill in the information below and delete any unused
sections.

You can also include images in this folder and reference them in the markdown. Each image must be less than
512 kb in size, and the combined size of all images must be less than 1 MB.
-->

## How it works

Reprogrammable wire-protocol emulator for the Jane Street Tiny Tapeout competition.

Fixed silicon will include a host image loader, dual front-ends (UART and FIFO/synchronous parallel), CRC, a small sequencer/interpreter, and hardware assists for an order-execution payload (order-book SRAM, parallel match, CAS). A compact binary image — compiled from JSON — is loaded into SRAM after every reset and configures timing, framing, and behaviour. See `DESIGN.md` and `memory.md`.

The current RTL is a skeleton top that holds outputs idle until those blocks land.

## How to test

1. RTL smoke: `cd test && make -B` (outputs stay low on the skeleton).
2. As the loader and front-ends are implemented, drive host load then exercise UART/FIFO stimulus from the same JSON used to build the protocol image.

## External hardware

None for the skeleton. Later: UART PMOD and/or a parallel FIFO-style host connection as pinout is assigned.
