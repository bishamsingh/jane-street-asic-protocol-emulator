# Toy market-data / order image — Shared Memory map

Authoring contract for `market_order_toy.json`. **Not** named in `docs/DESIGN.md`.
Compiler owns these slots; engines use absolute `LD`/`ST` / `LD_TBL` only.

Total Shared Memory: **8192 B** (`0x0000` … `0x1FFF`).

## Layout

| Offset | Size | Region |
|--------|------|--------|
| `0x0000` | 32 B | Image header + engine descriptors (Loader) |
| `0x0020` | 32 B | Timing + pin-channel table |
| `0x0040` | 768 B | Code (`0x040`…`0x33F`) — ~192 × 16-bit ops |
| `0x0340` | 64 B | Check / message templates (`LD_TBL` id 0) |
| `0x0380` | 64 B | Symbol / field-offset tables (`LD_TBL` id 1) |
| `0x03C0` | 64 B | Engine mailbox / IRQ scratch |
| `0x0400` | 1024 B | **Toy book** (see below) |
| `0x0800` | 512 B | MD RX ring / parse scratch |
| `0x0A00` | 512 B | Order RX ring / parse scratch |
| `0x0C00` | 256 B | Executor / ack TX scratch |
| `0x0D00` | … | Reserved / free through `0x1FFF` |

## Engine roles (image-assigned)

| Engine | Role | Channel `P` (sketch) |
|--------|------|----------------------|
| E0 | Market-data reader (RX + parse ticks) | CH0 `wire_rx` |
| E1 | Order / command reader | CH0 shared via arbiter + mailbox, or CH2 |
| E2 | Book update + toy matcher | — (mem only) |
| E3 | Ack / status / exec report TX | CH1 `wire_tx` |

## Toy book (`0x0400`, 1024 B)

Goal: **fit a demo**, not a real exchange.

- **8 symbols** × **2 sides** (bid/ask) × **4 levels** × **8 B/level** ≈ **512 B** levels  
- **8 × 16 B** symbol headers (id, last, flags) ≈ **128 B**  
- **~384 B** free in the book region for pads / free lists  

Level record (8 B, little-endian sketch):

```text
px_lo, px_hi, qty_lo, qty_hi, order_count, flags, pad0, pad1
```

## Message sketches (on wire — UART framed for TT pins)

Same echo-style framing as other starters until the compiler emits real parsers:

- MD tick: `0x10 …` price/qty/symbol fields + CRC8  
- Order new/cancel: `0x20` / `0x21 …` + CRC8  
- Ack / fill / reject: `0xA0` … TX from E3  

Exact byte layouts live in the JSON `4_higher_level_behaviour` section.

## Status

`json_to_binary.py` **emits** this map for `market_order_toy*` (3328 B image):

- **E0** `MD_READER`: `PM_GET` → mailbox `0x3C1` + flag `0x3C0`
- **E1** `HALT` (order reader reserved)
- **E2** `BOOK_BRIDGE`: on flag → `book[0]` @ `0x400` + ack mailbox `0x3C4`/`0x3C5`
- **E3** `ACK_TX`: ack mailbox → `PM_PUT` on CH1

Full UART frame parse / matcher still TBD; bit-level MD→TX path is what cocotb checks today.
