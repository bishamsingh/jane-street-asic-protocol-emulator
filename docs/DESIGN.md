# Jane Street Protocol Emulator ASIC — Design Document

| Field | Value |
|-------|-------|
| **Author** | bishamsingh |
| **Date** | 2026-12-30 |
| **Status** | Draft — architecture + ISA |
| **Platform** | Tiny Tapeout IHP SG13CMOS5L (`ihp-sg13cmos5l`) |
| **Target tiles** | **8×4** |
| **Competition deadline** | 11:59pm AoE, 18 January 2027 |
| **Top module** | `tt_um_bishamsingh_proto_emu` |
| **Engines** | **N = 4** (identical, parallel; `NUM_ENGINES`) |

Related docs: tooling → [`SETUP.md`](../SETUP.md); handoff → [`memory.md`](../memory.md); datasheet → [`info.md`](info.md).

---

## Overview

A reprogrammable wire-protocol engine for the [Jane Street Protocol Emulator ASIC competition](https://blog.janestreet.com/protocol-emulator-asic-competition/).

Protocols are authored as layered **JSON**. A host **Compiler** emits **one** machine-code image. After reset, the **Loader** writes that image into **shared Memory**. The fabric is:

- **Pin manager(s)** — sole owners of chip I/O  
- **Timing unit** — bit/baud ticks derived from `clk`  
- **N general-purpose execution engines** (3–5) — PIO-class ISA, programmed from the shared image  

Engines never drive pins directly. Roles (wire timing, framing, checks, higher-level behaviour) are image-assigned, not hard-wired RTL types. New protocols are primarily new JSON (+ compiler output).

---

## Goals

1. One shared machine-code image from a layered JSON protocol definition.
2. Loader fills shared Memory after reset and enters run mode.
3. Pin managers as the only path to `ui` / `uo` / `uio`.
4. Shared Timing unit so engines stay coherent on physical-layer timebases.
5. N = 3…5 parallel engines with a single compact ISA.
6. Fit the Tiny Tapeout 8×4 digital pin and ~32k-cell envelope.

---

## Constraints

| Constraint | Value |
|------------|--------|
| Process / flow | IHP 130 nm CMOS5L; Tiny Tapeout Verilog template + LibreLane |
| Area | **8×4** tiles; ~32k stdcell budget |
| I/O | `ui_in[7:0]`, `uo_out[7:0]`, `uio_*[7:0]`, `clk`, `rst_n`, `ena` — all digital |
| Memory | Volatile; one shared image reloaded after every `rst_n` |
| Clock | Board/`clk` domain (target 50 MHz); no on-chip PLL |
| Engines | Identical; **N ∈ {3,4,5}** chosen at build or from image header |

---

## Architecture

### Diagrams

| # | Figure | File |
|---|--------|------|
| 1 | System context | [`diagrams/01-system-context.svg`](diagrams/01-system-context.svg) |
| 2 | Run-time datapath | [`diagrams/02-runtime-datapath.svg`](diagrams/02-runtime-datapath.svg) |
| 3 | LOAD vs RUN | [`diagrams/03-load-vs-run.svg`](diagrams/03-load-vs-run.svg) |
| 4 | Shared Memory map | [`diagrams/04-memory-map.svg`](diagrams/04-memory-map.svg) |
| 5 | Engine internals | [`diagrams/05-engine-internals.svg`](diagrams/05-engine-internals.svg) |
| 6 | JSON → image → engines (example: `uart_request_response`) | [`diagrams/06-json-to-engines.svg`](diagrams/06-json-to-engines.svg) |

![System context](diagrams/01-system-context.svg)

![Run-time datapath](diagrams/02-runtime-datapath.svg)

### Big picture

The module relationships match Figure 1. Figure 2 shows run-time control and data between Timing, pin managers, and engines.

### Modules

| Module | Role |
|--------|------|
| **Compiler** (host) | JSON → one machine-code image. |
| **Loader** | Streams the image into shared Memory; checks header; run-ready or load-err. |
| **Shared Memory** | Single image + scratch/tables. All engines and managers read it. |
| **Timing unit** | Dividers from `clk` + image (baud / bit-tick / oversample). Engines and pin managers wait on ticks — not a second oscillator. |
| **Pin manager(s)** | Own pins (sample, drive, OE). Mediate load vs run. Reject conflicting drives. |
| **Engines ×N** | Identical ISA machines; parallel; roles from the image. |

Programmability = Compiler + shared image + engines (not a soft CPU).

### Typical engine roles (image-defined)

| Engine | Example role |
|--------|----------------|
| 0 | Physical RX timing / shifting |
| 1 | Framing / length |
| 2 | Check + dispatch |
| 3 | Respond / TX |

Coordination via shared scratch and `IRQ` / `WAIT_IRQ`.

---

## ISA

![Engine internals](diagrams/05-engine-internals.svg)

### Engine state

| Resource | Width | Notes |
|----------|-------|--------|
| PC | — | Into shared image; per-engine base + offset |
| `X`, `Y` | 8-bit | Scratch / counters |
| `OSR`, `ISR` | 8-bit | Out / in shift registers |
| `P` | 4-bit | Bound pin-manager channel |
| `F` | flags | `Z`, `C` |
| Stall | — | Waiting on Timing tick, pin event, or peer IRQ |

No call stack and no 32-bit ALU in v1.

### Encoding

16-bit instructions:

```text
[15:12] opcode
[11:8]  field A   (reg / cond / count hi / channel field)
[7:0]   field B   (imm8 / offset / count lo / PM payload)
```

Far jumps and wide loads may consume a following literal halfword.

### Opcodes

**Flow:** `JMP`, `JMP_Z`, `JMP_NZ`, `JMP_C`, `JMP_NC`, `WAIT_IRQ n`, `IRQ n`, `HALT`

**Regs / ALU:** `SET r,imm`, `MOV dst,src`, `INCR`/`DECR`, `ADD`/`SUB`/`AND`/`OR`/`XOR` (8-bit; set `Z`)

**Shift:** `OUT_SHIFT n`, `IN_SHIFT n` (n=1…8), `SET_OSR`, `SET_ISR`

**Pin manager:** `PM_CFG`, `PM_WAIT cond`, `PM_GET`, `PM_PUT`, `PM_TICK imm` (stall on Timing ticks)

**Memory:** `LD X,[imm]`, `ST [imm],X`, `LD_TBL X,Y` (`X ← MEM[table_base+Y]`)

**Assist:** `CRC8 X, poly` — update CRC in `Y` from byte `X` (optional if area tight; prefer keep for layer-3 checks)

### Pin-manager rules

- Engines issue only PM_* ops on channel `P` (or A-field override where allowed).
- Pin managers return samples/events into `C` / `ISR` per `PM_CFG`.
- Load mode: Loader uses a reserved channel or mux; engines gated off until run-ready.

### Timing unit

- Inputs: `clk`, image divisor fields (and optional oversample ratio).
- Outputs: tick strobes (bit-time, baud×16, etc.) consumed by `PM_TICK` / `PM_WAIT`.
- One clock domain; no PLL.

### Not in v1 ISA

Multiply, call/return, nested interrupt stacks, private per-engine code RAM, direct pin poke.

---

## Interfaces and protocols

### Chip ports

```verilog
module tt_um_bishamsingh_proto_emu (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
```

### Loader ↔ host

![LOAD vs RUN](diagrams/03-load-vs-run.svg)

After `rst_n`, pin managers expose a load path; host streams the shared image (byte + handshake). Success → run; engines start at image entry PCs. Exact load pins TBD in a follow-on pass.

### Shared image (sketch)

```text
header: magic, version, N, length, header CRC
timing / pin-channel tables
engine[i]: entry_pc, channel P
code blobs (16-bit ops)
scratch + tables (match/extract, etc.)
```

Compiler and RTL lock `VERSION` together.

### Compiler

```bash
python tools/json_to_binary.py <protocol.json> <image.bin>
```

JSON layers map onto engine programs and tables (physical → timing/PM; framing/check/behaviour → engine code + `LD_TBL` data). Worked example: [`protocols/uart_request_response/uart_request_response.json`](../protocols/uart_request_response/uart_request_response.json) (see Figure 6 and **Compiler JSON → image mapping**). Encodings in **ISA encodings and condition enums**.

---

## PR Plan

| PR | Focus |
|----|--------|
| **1** | Design doc + README |
| **2** | Top rename + pin metadata stubs |
| **3** | Loader + shared Memory |
| **4** | Timing unit + pin manager(s) + load/run mux |
| **5** | Compiler + golden image |
| **6** | Engine ×N + ISA decode/exec |
| **7** | End-to-end image-driven demo + 8×4 harden |
| **8** | Tests + submission write-up |

---

## ISA encodings and condition enums

Locks the 16-bit instruction word, opcode map, field decodes, and pin-manager / Timing condition codes for engine RTL and the host compiler. Immediates and offsets are little-endian in the shared image (low byte at the lower address).

### Word layout

Every instruction is one 16-bit halfword. Jump and load forms may consume one trailing literal halfword (`LIT`) immediately after the op word.

```text
 15        12 11         8 7                    0
+------------+------------+----------------------+
|     OP     |     A      |          B           |
+------------+------------+----------------------+
                 optional LIT [15:0] when A[3]=1
                 on JMP* and LD/ST
```

| Field | Bits | Role |
|-------|------|------|
| `OP` | `[15:12]` | Primary opcode |
| `A` | `[11:8]` | Reg / ALU·SHIFT control / PM command / LIT enable |
| `B` | `[7:0]` | Imm8, near offset, src select, IRQ line, or condition |
| `LIT` | next halfword | Far PC offset or absolute Memory address |

**PC model.** Architected PC is `engine_base + offset` (`engine_base` from the image header). `JMP*` writes `offset` (near from `B`, far from `LIT`). A `LIT` fetch advances the stream by one extra halfword before the taken or fall-through next op.

### Opcode map

| `OP` | Mnemonic | Summary |
|------|----------|---------|
| `0x0` | `JMP` | Unconditional jump |
| `0x1` | `JMP_Z` | Jump if `Z` |
| `0x2` | `JMP_NZ` | Jump if not `Z` |
| `0x3` | `JMP_C` | Jump if `C` |
| `0x4` | `JMP_NC` | Jump if not `C` |
| `0x5` | `WAIT_IRQ` | Stall until IRQ line asserted |
| `0x6` | `IRQ` | Assert peer IRQ line |
| `0x7` | `HALT` | Stop engine |
| `0x8` | `SET` | `reg ← imm8` |
| `0x9` | `MOV` | Register ← register |
| `0xA` | `ALU` | 8-bit ALU → dst; updates `Z`/`C` |
| `0xB` | `SHIFT` | `IN_SHIFT` / `OUT_SHIFT` by `n` bits |
| `0xC` | `PM` | Pin-manager command on channel `P` |
| `0xD` | `LD` / `ST` | Load or store (imm8 or absolute `LIT`) |
| `0xE` | `LD_TBL` | `X ← MEM[table_base(B) + Y]` |
| `0xF` | `CRC8` | `Y ← crc8_update(Y, X, poly=B)` |

### Field decode by opcode

**Register enum** (shared by `SET` / `MOV`): `0=X`, `1=Y`, `2=OSR`, `3=ISR`.

**Flow — `JMP*` (`OP=0…4`)**

| Bits | Meaning |
|------|---------|
| `A[3]` | `0` = near: `offset ← zero_extend(B)`; `1` = far: consume `LIT`, `offset ← LIT` |
| `A[2:0]` | Must be `000`; else illegal |
| `B` | Near offset when `A[3]=0`; ignored when far |

Taken: `PC_offset ← offset`. Fall-through advances past the op and past `LIT` if present.

**`WAIT_IRQ` (`OP=5`), `IRQ` (`OP=6`)** — `A=0`; `B[3:0]` = line `0…15`; `B[7:4]=0`. `WAIT_IRQ` stalls until asserted. `IRQ` asserts toward peers for one engine cycle.

**`HALT` (`OP=7`)** — `A=B=0`. Engine halts; IRQs do not resume it in v1.

**`SET` (`OP=8`)** — `A[1:0]` = dst reg; `A[3:2]=00`; `B` = imm8.

**`MOV` (`OP=9`)** — `A[1:0]` = dst; `B[1:0]` = src; remaining `A`/`B` bits must be `0`.

**`ALU` (`OP=0xA`)**

| Bits | Meaning |
|------|---------|
| `A[1:0]` | `0=ADD`, `1=SUB`, `2=AND`, `3=XOR` |
| `A[3:2]` | Dst: `0=X`, `1=Y` (`2`/`3` illegal) |
| `B` | Imm8 second operand |

Result → dst. `Z` iff result is zero. `C` set on unsigned carry (ADD) or borrow (SUB); unchanged for AND/XOR.

**`SHIFT` (`OP=0xB`)**

| Bits | Meaning |
|------|---------|
| `A[3]` | `0` = `OUT_SHIFT` (from `OSR`); `1` = `IN_SHIFT` (into `ISR`) |
| `A[2:0]` | `nbits = A[2:0] + 1` → count `1…8` |
| `B` | Must be `0` |

**`PM` (`OP=0xC`)** — acts on bound channel `P`.

| `A[3:0]` | Mnemonic | `B` |
|----------|----------|-----|
| `0` | `PM_CFG` | Config imm (mode / sense / packing; detail with pin-manager elab) |
| `1` | `PM_WAIT` | Condition enum in `B[3:0]` (stall until true) |
| `2` | `PM_GET` | Must be `0`; sample → `ISR` / flags per `PM_CFG` |
| `3` | `PM_PUT` | Must be `0`; transmit byte from `OSR` |
| `4` | `PM_TICK` | Condition enum in `B[3:0]` (stall on Timing strobe) |
| `5…15` | — | Illegal |

**`LD` / `ST` (`OP=0xD`)**

| Bits | Meaning |
|------|---------|
| `A[0]` | `0` = `LD` (`X ← MEM[addr]`); `1` = `ST` (`MEM[addr] ← X`) |
| `A[3]` | `0` = near addr `zero_extend(B)`; `1` = absolute addr from `LIT` |
| `A[2:1]` | Must be `00` |
| `B` | Near address when `A[3]=0`; ignored when far |

**`LD_TBL` (`OP=0xE`)** — `A=0`; `B` = table id. `X ← MEM[table_base(B) + Y]` with bases from the image table directory.

**`CRC8` (`OP=0xF`)** — `A=0`; `B` = polynomial. Updates `Y` from data byte `X` (seed = current `Y`).

### Condition enum (`PM_WAIT` / `PM_TICK`)

`B[3:0]` when `OP=PM` and `CMD ∈ {WAIT, TICK}`; `B[7:4]` must be `0`.

| `B[3:0]` | Name | Meaning |
|----------|------|---------|
| `0` | `LEVEL0` | Channel level low |
| `1` | `LEVEL1` | Channel level high |
| `2` | `RISE` | Rising edge |
| `3` | `FALL` | Falling edge |
| `4` | `BIT_TICK` | Timing bit-period strobe |
| `5` | `BAUD16` | Timing ×16 baud strobe |
| `6` | `BYTE_RDY` | Assembled RX byte ready |
| `7` | `TX_EMPTY` | TX shift path empty |
| `8…15` | — | Illegal |

`PM_WAIT` accepts level/edge/`BYTE_RDY`/`TX_EMPTY` per `PM_CFG`. `PM_TICK` accepts `BIT_TICK` or `BAUD16`; other codes on `TICK` are illegal in v1.

### Illegal encodings and traps

Checked before execute:

1. Any reserved / “must be 0” field nonzero; `PM.CMD ≥ 5`; condition or IRQ line out of range.
2. `ALU` with `A[3:2] ≥ 2`; `SHIFT` with `B ≠ 0`.
3. `A[3]=1` (`LIT`) when `OP` ∉ `{JMP, JMP_Z, JMP_NZ, JMP_C, JMP_NC, LD/ST, SHIFT}` (`SHIFT` uses `A[3]` for `IN_SHIFT` vs `OUT_SHIFT`, not LIT).
4. `LIT` fetch past the engine code bound or image end.
5. `LD`/`ST`/`LD_TBL` address outside Shared Memory, or unknown `LD_TBL` table id.

**Trap (v1):** sticky `FAULT` visible to Loader/status; stall cleared; engine enters the same halted state as `HALT`. No exception stack. Compilers must not emit illegal forms; RTL still detects them so bad images fail closed.

### Implementation notes

- Decode `OP`/`A`/`B` in one cycle; one extra fetch cycle only when `LIT` is required. PM/Timing waits stall PC until the condition fires.
- Only `ALU` (and PM sample paths that write `C`/`Z` under `PM_CFG`) update flags used by `JMP_*`.
- `OR`, `NOT`, `INCR`, and `DECR` are compiler macros over `SET`/`ALU`/`MOV`, not native opcodes.

---

## Pin-manager channels

Engines never name Tiny Tapeout pins. Each engine holds a 4-bit channel id `P` (ISA field; values `0…7`). All `PM_*` ops target a logical channel. The **pin manager** alone maps channels → `ui_in` / `uo_out` / `uio_*` and is the sole writer of `uio_oe`.

### Default channel map

Reset / image-default bindings (image may rebind spare bits; see table layout):

| CH (`P`) | TT binding | Dir | Role |
|----------|------------|-----|------|
| **0** | `ui_in[7]` | in | Wire RX (run) |
| **1** | `uo_out[7]` | out | Wire TX (run) |
| **2** | `uio[7:0]` | bidir | LOAD data bus (8-bit parallel) |
| **3** | `ui_in[0]` / `[1]` / `[2]` | in | LOAD: `load_req` / `load_done` / `load_stb` |
| **4** | `uo_out[0]` / `[1]` / `[2]` / `[3]` | out | LOAD: `load_ack` / `run_ready` / `load_err` / `busy`; RUN status aliases of the same bits |
| **5** | SPI composite (v1 hardwired) | bidir | `PM_GET` → `{0,0,0,0,0,ui[6]=CS_n,ui[5]=SCLK,ui[4]=MOSI}`; `PM_PUT` → `uo[6]=MISO` |
| **6** | unbound | — | Spare |
| **7** | unbound | — | Spare |

Notes:

- CH2 is one logical channel spanning the full `uio` byte (data + OE driven as a unit during LOAD).
- CH3/CH4 pack multi-bit handshake into one channel each; `PM_GET` / `PM_PUT` transfer the packed field (LSB = bit index 0 of the binding).
- CH5 is the SPI mode-0 slave port used by `tools/lib_spi.py` (`use_library` / `spi.slave_echo_byte`). Image pinchan may document it; RTL currently hardwires the packing above (full table decode still TBD).
- Leftover TT bits (`ui_in[3]`, `uo_out[4:5]`, and any unused `uio` after rebind) may be claimed by CH6–7 via the image table later.
- `clk`, `rst_n`, and `ena` are not channels.

### Pin-channel table (image)

One record per channel, **2 bytes**, eight records (`P=0…7`), contiguous in the image after the timing table:

| Byte | Bits | Field | Encoding |
|------|------|-------|----------|
| 0 | `[7:6]` | `dir` | `00`=in, `01`=out, `10`=bidir, `11`=unbound |
| 0 | `[5:4]` | `tt_group` | `00`=UI (`ui_in`), `01`=UO (`uo_out`), `10`=UIO, `11`=reserved |
| 0 | `[3:1]` | `bit` | First TT bit index `0…7` |
| 0 | `[0]` | `width_m1` | `0` → 1-bit; `1` → 8-bit (only legal for UIO / CH2-style bus) |
| 1 | `[7]` | `default_level` | Idle drive (outs) or expected idle sample (ins); ignored if unbound |
| 1 | `[6]` | `sync` | `0`=level (combinational sample / async drive hold); `1`=sample or update on Timing tick |
| 1 | `[5:0]` | `rsvd` | Must be `0` in v1 |

Rules:

- `dir=unbound` → channel ignores `PM_PUT`/`PM_GET` (returns 0 / no-op); no TT ownership.
- Multi-bit CH3/CH4 defaults use `width_m1=0` and consecutive bits starting at `bit` (CH3: bits 0..2; CH4: bits 0..3); packed value width is fixed by the default map, not by `width_m1`.
- Only UIO rows may set `width_m1=1` (full-byte bus). UI/UO rows are 1-bit unless the packed CH3/CH4 convention above applies.
- Compiler emits the eight records; Loader installs them before asserting `run_ready`.
- Two engines must not be assigned overlapping TT bits; overlap is a compile-time error. Runtime still guards same-channel `PM_PUT` collisions (below).

### Packed handshake aliases (CH3 / CH4)

| Channel | Bit | LOAD name | RUN alias |
|---------|-----|-----------|-----------|
| CH3 | 0 | `load_req` | (host; ignored after `run_ready`) |
| CH3 | 1 | `load_done` | (host; ignored after `run_ready`) |
| CH3 | 2 | `load_stb` | (host; ignored after `run_ready`) |
| CH4 | 0 | `load_ack` | status: ack/heartbeat optional |
| CH4 | 1 | `run_ready` | sticky run indicator |
| CH4 | 2 | `load_err` | sticky OR **`pin_err`** while RUN |
| CH4 | 3 | `busy` | Loader/Memory busy; RUN may mirror engine stall aggregate |

`PM_GET CH3` returns `{0,0,0,0,0, stb, done, req}`. `PM_GET`/`PM_PUT` on CH4 use the same bit order. CH0/CH1 are 1-bit; value in LSB of the PM payload byte.

### LOAD vs RUN mux

| Phase | Condition | Who owns CH2–4 | Engines | CH0 / CH1 |
|-------|-----------|----------------|---------|-----------|
| **LOAD** | After `rst_n`, before `run_ready` | **Loader only** | Gated (no `PM_*` retire) | Held idle per `default_level` / OE off for TX |
| **RUN** | `run_ready` sticky-high, `load_err` clear | Released; CH2–4 available if image rebound, else status-only on CH4 | Active; `PM_*` on bound `P` | Active (RX/TX) |

Behaviour:

1. On `rst_n` release: pin manager forces the default LOAD map, drives `uio_oe` for CH2 as needed, deasserts `run_ready`, clears sticky errors.
2. Host pulses `load_req` / `load_stb` on CH3; Loader ACKs on CH4 and writes Memory via CH2.
3. Successful header+CRC → `run_ready=1`; engines ungated at image entry PCs. Failed load → `load_err=1`, stay in LOAD.
4. After `run_ready`, CH0/CH1 follow image `sync`/`dir`. Loader must not issue further CH2–4 traffic; RTL ignores host LOAD strobes while `run_ready`.

### Conflict and OE

| Rule | Spec |
|------|------|
| **Drive conflict** | Two (or more) `PM_PUT` to the **same** channel retiring in the **same** Timing tick (or same `clk` edge if `sync=level`) → reject updates; set sticky **`pin_err`**. Channel keeps prior value. |
| **`pin_err`** | Sticky until `rst_n`. While RUN, OR into CH4 bit 2 (`load_err` alias). Engines may `PM_GET` CH4; no software clear in v1. |
| **OE ownership** | **Only** the pin manager drives `uio_oe[7:0]`. Engines and Loader never touch OE wires. |
| **OE policy** | `dir=in` or unbound → OE bit(s) `0`. `dir=out` → OE `1` for owned bit(s). `dir=bidir` → OE follows last `PM_CFG`/PUT direction or LOAD byte-phase (output while Loader writes CH2; input when host drives). |
| **UO / UI** | `uo_out` bits not owned by any bound out/bidir channel hold `default_level`. Unowned `ui_in` bits are ignored. |

### Implementable checklist

- [ ] Channel table decode: 8 × 2 B → per-channel `{dir, tt_group, bit, width, default_level, sync}`
- [ ] Mux: LOAD path (Loader ↔ CH2–4) vs RUN path (engines ↔ CH0/1 + optional CH5–7)
- [ ] Arbiter: same-tick multi-`PM_PUT` → `pin_err`, no partial update
- [ ] Single OE driver block for all `uio_oe` bits
- [ ] Defaults above hard-wired as post-reset table; image overlay after successful load header

---

## Engine count and Memory depth

![Shared Memory map](diagrams/04-memory-map.svg)

### Decision (locked)

| Parameter | Locked value | Shrink path |
|-----------|--------------|-------------|
| **Engine count N** | **4** | Drop to **3** only if synthesis / place-and-route is tight after a working N=4 demo |
| **Shared Memory depth** | **8192 B** (13-bit byte address) via IHP `RM_IHPSG13_1P_2048x32` 1P SRAM | Compiler owns the map (code / tables / scratch). LOAD vs RUN time-mux onto one port. |
| **RTL parameter** | `NUM_ENGINES = 4` | Image header field `N` must satisfy `N ≤ NUM_ENGINES`; unused engines sit in `HALT` |

**Policy:** lock **N=4** and **MEM=8192 B** (SRAM). The compiler assigns code, tables, and scratch within that space; engines do not malloc. Prefer filling the map with useful image content over leaving the die as FF filler.

### Why N=4

Image-defined roles map cleanly onto four identical engines without folding TX into the respond path:

| Engine | Canonical role |
|--------|----------------|
| 0 | RX timing / bit or baud shifting |
| 1 | Framing / length / sync |
| 2 | Check + respond / higher-level behaviour |
| 3 | TX timing / reply shifting |

N=3 collapses check/respond with TX (or framing with check) and raises IRQ / scratch contention. N=5 is attractive for splitting check from respond, but each engine carries PC, X/Y, OSR/ISR, P, flags, and decode; that cost is paid whether the fifth engine is used or not. Recommendation:

- **Build and demo at N=4.**
- If synth or PnR is tight → retarget `NUM_ENGINES=3` and fold TX into engine 2.
- If util after the N=4 demo is still &lt;~60% → optionally open N=5 for a cleaner check/respond split; otherwise stay at 4.

RTL instantiates a fixed array sized by `NUM_ENGINES`. The Loader / run-ready path reads header `N` and requires `N ≤ NUM_ENGINES`. Engines `N … NUM_ENGINES-1` are held in `HALT` (no fetch, no PM requests). Compilers targeting fewer engines simply emit a smaller header `N` and leave the spare engines halted.

### Why 8192 B (SRAM)

Flip-flop RAM at 512 B left most of the 8×4 die as filler. An IHP **2048×32** single-port SRAM gives the compiler **8 KB** for programs, tables, and scratch (~16×), while LOAD/RUN phasing means one physical port is enough. Private engine state (`X`/`Y`/`OSR`/`ISR`/…) stays in small regs; Shared Memory holds the image and volatile workspace the **compiler** places.

### Memory map sketch (8192 B — proposed bases)

Bases below are **proposals** for compiler and RTL to share. Exact region base addresses must be locked with the final image header layout. Low addresses keep the small demo image working; the rest is compiler-owned scratch/code headroom.

```text
Offset    Size    Region
------    ----    ------
0x000     32 B    Header + engine descriptor tables
                  magic, version, N, length, header CRC,
                  engine[i].entry_pc, engine[i].P, …
0x020     32 B    Pin / timing configuration
                  baud/bit divisors, oversample, PM channel map
0x040    320 B    Code blobs (16-bit ops)
                  ~160 instructions total ≈ 40 / engine @ N=4
                  contiguous or per-engine sub-ranges via entry_pc
0x180    128 B    Scratch + LD_TBL tables
                  shared coordination, extract/match helpers
------    ----
0x2000            end (8192 B)
```

Byte addressing; instruction fetch uses halfword pairs (`PC` indexes 16-bit words inside the code region). `LD` / `ST` / `LD_TBL` use absolute or table-relative byte addresses within this map. Unused header descriptor slots for halted engines may be zeroed.

**256 B fallback (if forced):** keep header (≤32 B) and pin/timing (≤32 B); shrink code to ~128–160 B and scratch/tables to ~64 B. Compilers must then emit tighter programs (shared helpers, fewer unrolled shifts).

### Open item (do not defer past header freeze)

Exact region base addresses (and any length fields that relocate code vs scratch) must be fixed when the image header layout is finalized. Until then, treat `0x00` / `0x20` / `0x40` / `0x180` as the working sketch for the low image; bytes above the demo image through `0x1FFF` are compiler-owned scratch/code. RTL Memory depth default is **8192**; address width follows (`$clog2(DEPTH)`).

### Summary

- **Lock:** `NUM_ENGINES=4`, Memory **8192 B** (SRAM), header `N ≤ NUM_ENGINES`, unused → `HALT`.
- **Shrink only under area pressure:** N→3 or MEM→256 B after measured need—not before.
- **N=5** only if utilization after an N=4 demo remains comfortably low (~&lt;60%).
- **Tie** proposed bases `0x00`, `0x20`, `0x40`, `0x180` to the final shared-image header layout.

---

## CRC8 assist

**Decision:** Keep CRC8 as a first-class ISA assist. Encoding `OP = 0xF` is reserved for it whether or not the RTL cell is synthesized.

### Motivation

Layer-3 JSON (`3_error_detection`) commonly specifies an 8-bit CRC over payload bytes. A one-cycle byte update keeps check/respond engines short and frees instruction budget for framing and dispatch. Soft XOR/SHIFT loops remain correct but burn many cycles per byte; the assist is an accelerator, not a second protocol stack.

### Opcode

| Field | Bits | Value / meaning |
|-------|------|-----------------|
| opcode | `[15:12]` | `0xF` (`CRC8`) |
| A | `[11:8]` | reserved `0` (v1) |
| B | `[7:0]` | polynomial; `B = 0` → use image default poly |

**Semantics (one engine cycle):**

```text
Y ← crc8_update(Y, X, poly)
```

- `X` — data byte (already shifted in or loaded).
- `Y` — running CRC; must be seeded with the image init value before the first update.
- `poly` — `B` if `B ≠ 0`, else the image default from the check table.
- Result written only to `Y`. `X` unchanged.

**Flags:**

| Flag | Effect |
|------|--------|
| `Z` | Set iff post-update `Y == 0` (convenient for “CRC OK” after final compare/XOR) |
| `C` | Unchanged |

No memory side effects; no pin-manager traffic.

### Image / compiler contract

Poly and init live in the shared image check table produced from JSON layer-3 (`method`, `polynomial`, `initial_value`). The `CRC8` op accelerates the byte update only; it does **not** embed poly/init in RTL constants beyond the optional image-default path when `B = 0`.

Typical program shape:

1. `SET Y, init` (or load init from the check table).
2. For each covered byte: place byte in `X`, execute `CRC8` (imm poly or `B = 0`).
3. Compare `Y` to the received check byte (or emit `Y` into the reply template).

Compiler may emit either an explicit poly imm or `B = 0` once the image default is installed. Encoding of the check-table words is fixed with the layer→blob mapping (see Compiler JSON → image mapping); this section only locks the op behaviour.

### RTL shape

- **One shared combinational** `crc8_update` cell for the chip.
- Engines mux onto that cell by engine id (same pattern as other shared assists): at most one engine executes `CRC8` per cycle; decode stalls or serializes contending issuers if needed.
- Cell inputs: current `Y`, `X`, resolved `poly`. Output: next `Y`.
- No CRC16 / CRC32 hardware in v1. Wider checks, if ever required, stay soft or deferred.

### Enable gate

```verilog
parameter ENABLE_CRC8 = 1;  // default on
```

| `ENABLE_CRC8` | Behaviour |
|---------------|-----------|
| `1` | Decode `OP=0xF` → shared update cell; `Y`/`Z` as above. |
| `0` | Cell omitted from synthesis. `OP=0xF` encoding stays **reserved** (must not be reused). Issuing `CRC8` is illegal / trapped as NOP+fault per engine policy TBD with opcode enums. |

Host/compiler path when disabled: emit a soft-CRC sequence from the existing ALU — `XOR` / `SHIFT` (`OUT_SHIFT` / `IN_SHIFT` or equivalent bit loops) implementing the same `crc8_update` over `X` into `Y`. Functional parity with the assist; latency only.

### Area decision rule

1. Land engines + Memory + Timing + pin managers with `ENABLE_CRC8 = 1`.
2. At the **first area checkpoint** (post-synth cell count vs ~32k budget, with N and Memory depth chosen), measure the shared CRC8 cell + mux incremental cost.
3. If the design is over budget and CRC8 is among the cheapest recoverable slices, set `ENABLE_CRC8 = 0` for that build; keep `OP=0xF` reserved; rely on soft-CRC in images.
4. Prefer keep: layer-3 checks are common, the cell is small relative to N engines, and soft-CRC pressure on the instruction budget is real under tight baud/gap timing.


### Lock summary

| Item | Lock |
|------|------|
| Keep assist | Yes (`OP = 0xF`) |
| Update | `Y ← crc8_update(Y, X, poly)` |
| Poly | `B`, or image default if `B = 0` |
| Init | Image check table (JSON layer-3); software seed of `Y` |
| Hardware | One shared combinational cell, muxed by engine id |
| Parameter | `ENABLE_CRC8 = 1`; may drop at first area checkpoint |
| Encoding if dropped | Remains reserved |
| Fallback | Soft CRC via `XOR` / `SHIFT` |
| Wider CRC | Not in v1 |

---

## Compiler JSON → image mapping

![JSON layers to image to engines](diagrams/06-json-to-engines.svg)

**Worked example.** Figure 6 and the layer map below are illustrated by [`protocols/uart_request_response/uart_request_response.json`](../protocols/uart_request_response/uart_request_response.json): UART physical timing, fixed-length framing, CRC8 error detection, and higher-level echo/status request–response behaviour. Compile with `python tools/json_to_binary.py protocols/uart_request_response/uart_request_response.json out.bin [--map]`.

**Jane Street starter + stretch (same four layers):** [`spi_request_response.json`](../protocols/spi_request_response/spi_request_response.json), [`i2c_request_response.json`](../protocols/i2c_request_response/i2c_request_response.json), stretch stubs [`usb_low_speed_stub.json`](../protocols/usb_low_speed_stub/usb_low_speed_stub.json) and [`ethernet_10mbit_stub.json`](../protocols/ethernet_10mbit_stub/ethernet_10mbit_stub.json). v1 compiler still emits the shared bring-up image (E3 demo); full layer→ISA emission is later.

This section locks how layered protocol JSON becomes the single shared image consumed by the Loader. Exact field encodings remain with the opcode and table-format sections; the pipeline and ownership below are fixed.

### Pipeline

```text
protocol.json  →  validate  →  one image
```

Image section order (contiguous, little-endian where multi-byte):

| # | Section | Contents |
|---|---------|----------|
| 1 | **header** | magic, `VERSION`, `N`, total length, header CRC, flags from top-level keys |
| 2 | **timing** | baud/bit divisors, sample point, idle / gap fields |
| 3 | **pinchan** | default channel map / preset from `interface_type` |
| 4 | **engine[]** | per engine: `entry_pc`, bound channel `P` |
| 5 | **code** | concatenated 16-bit ISA blobs (engine entry points reference offsets) |
| 6 | **tables** | length / SOF / EOF, check, match / extract / response |
| 7 | **scratch** | zeroed or reserved workspace for run-time state |

Compiler and RTL lock `VERSION` together. A header `VERSION` the Loader does not recognize is a hard load failure.

### Top-level keys

| JSON key | Image effect |
|----------|----------------|
| `protocol` | Header identity / flags (diagnostic; not an RTL type) |
| `interface_type` | Header flags + **pinchan** preset (e.g. UART vs FIFO channel defaults) |

Unknown top-level keys that are not documented layers are rejected (see Validation).

### Layer → blob map

| JSON layer | Primary blobs | Notes |
|------------|---------------|--------|
| `1_physical_timing` | **timing** + default **pinchan** | Dividers and sample/idle/gap; no engine microcode required for the timebase itself |
| `2_framing` | **code** (engine 1) + length / SOF / EOF **tables** | Frame boundaries and length determination |
| `3_error_detection` | check **table** + CRC8 / soft ops in **code** | Prefer `CRC8` assist when present; else table-driven soft check |
| `4_higher_level_behaviour` | match / extract / response **tables** + **code** (engines 2 / 3) | Message recognition and reply construction |

### Engine roles (N = 4)

Canonical assignment (image-defined; engines remain identical RTL):

| Engine | Role | Typical sources |
|--------|------|-----------------|
| E0 | Physical RX | timing-driven shift / sample via PM_*; `entry_pc`, `P` from **engine[]** |
| E1 | Frame | `2_framing` code + length / SOF / EOF tables |
| E2 | Check / dispatch | `3_error_detection` + dispatch into higher-level tables |
| E3 | Respond / TX | `4_higher_level_behaviour` response path + TX via PM_* |

`entry_pc` and channel `P` for every engine are stored in the **engine[]** section of the image. Coordination uses shared scratch and `IRQ` / `WAIT_IRQ` as elsewhere in this document.

### Code generation rules

| JSON construct | Compiler output |
|----------------|-----------------|
| `recognized_messages` (and similar message lists) | **tables** (match / extract / response rows) |
| response `template` arrays | packed **bytes** in tables (placeholders resolved to offsets / immediates) |
| control flow implied by framing / check / reply | **16-bit ISA** in **code** |
| JSON `states` arrays | **ignored as RTL FSMs** — documentary / compiler hints only; no hard-wired state machine is emitted into the fabric |

Messages become data the engines walk with `LD_TBL` and peers; they do not become named RTL blocks.

### CLI

```bash
python tools/json_to_binary.py <in.json> <out.bin>
python tools/json_to_binary.py <in.json> <out.bin> --map
```

`--map` prints a human-readable section map (offsets / sizes / engine entry points) without changing the binary. `VERSION` in the emitted header must match the RTL Loader constant.

### Validation rules

1. Required layers for a compilable image: `1_physical_timing`, `2_framing`, `3_error_detection`, `4_higher_level_behaviour` (plus documented top-level `protocol` / `interface_type` as applicable).
2. **Unknown layer keys = hard error.** The compiler does not silently skip or stash unrecognized layer objects.
3. **New layers require a `VERSION` bump** agreed with RTL (Loader + any section parsers). Old images remain loadable only under their original `VERSION`.
4. Reject inconsistent cross-layer references (e.g. response fields not covered by extract / fixed length) before emitting an image.
5. `N` in the header is 4 for this assignment; engine count and `engine[]` length must agree.


With this mapping locked, PR **5** (Compiler + golden image) can emit a stable `out.bin` that PR **3**/**6** Loader and engines consume without further JSON-shape churn.

