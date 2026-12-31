# SPDX-FileCopyrightText: © 2024 Tiny Tapeout / 2025 JaneSt
# SPDX-License-Identifier: Apache-2.0

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge


def is_rtl_hierarchy(dut) -> bool:
    """True when engines/memory exist as hierarchy (RTL sim).

    Gate-level netlists are flattened: u_eng0 / u_mem are not child handles.
    """
    try:
        _ = dut.user_project.u_eng0
        return True
    except AttributeError:
        return False


def eng(dut, idx: int):
    """Return engine handle, or None under gate-level sim."""
    if not is_rtl_hierarchy(dut):
        return None
    return getattr(dut.user_project, f"u_eng{idx}")


def crc8(data: bytes, poly: int = 0x07, init: int = 0x00) -> int:
    crc = init
    for b in data:
        crc ^= b
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ poly) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc


def make_image(payload: bytes = b"", n_engines: int = 4, version: int = 1, flags: int = 0) -> bytes:
    """Build a minimal valid v1 image (header + optional payload)."""
    body = bytearray(8)
    body[0] = 0x4A
    body[1] = 0x53
    body[2] = version
    body[3] = flags
    length = 8 + len(payload)
    body[4] = length & 0xFF
    body[5] = (length >> 8) & 0xFF
    body[6] = crc8(bytes(body[0:6]))
    body[7] = n_engines
    return bytes(body) + payload


async def reset_dut(dut):
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 4)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 2)


def wire_rx_bit(ui: int) -> int:
    """ui_in[7] = wire_rx."""
    return (ui >> 7) & 1


def wire_tx_bit(uo: int) -> int:
    """uo_out[7] = wire_tx (only meaningful once run_ready)."""
    return (uo >> 7) & 1


def spi_miso_bit(uo: int) -> int:
    """uo_out[6] = SPI MISO (CH5 PUT; only meaningful once run_ready)."""
    return (uo >> 6) & 1


def status_bits(uo: int) -> dict:
    return {
        "load_ack": (uo >> 0) & 1,
        "run_ready": (uo >> 1) & 1,
        "load_err": (uo >> 2) & 1,
        "busy": (uo >> 3) & 1,
        "spi_miso": (uo >> 6) & 1,
        "wire_tx": (uo >> 7) & 1,
    }


async def set_wire_rx(dut, level: int):
    """Drive wire_rx (ui_in[7]); keep lower LOAD bits clear for RUN I/O."""
    dut.ui_in.value = (1 << 7) if level else 0


# SPI mode-0 slave pins (pin_manager CH5): CS=ui[6], SCLK=ui[5], MOSI=ui[4], MISO=uo[6]
# Half-period must cover engine poll+sample (PM_GET path ~tens of cycles).
SPI_HALF_CYCLES = 200


def _spi_ui(cs: int, sclk: int, mosi: int) -> int:
    """Pack SPI host drives; LOAD bits and UART RX left clear."""
    return ((cs & 1) << 6) | ((sclk & 1) << 5) | ((mosi & 1) << 4)


async def spi_idle(dut):
    """CS high, SCLK low, MOSI low."""
    dut.ui_in.value = _spi_ui(1, 0, 0)
    await ClockCycles(dut.clk, 4)


async def spi_host_xfer_byte(
    dut,
    mosi_byte: int,
    half_cycles: int = SPI_HALF_CYCLES,
) -> int:
    """Mode-0 master xfer: drive MOSI, sample MISO on rising SCLK. Returns MISO byte."""
    miso_bits = []
    dut.ui_in.value = _spi_ui(0, 0, 0)  # CS low, SCLK idle low
    await ClockCycles(dut.clk, half_cycles * 2)
    for i in range(7, -1, -1):
        mosi = (mosi_byte >> i) & 1
        dut.ui_in.value = _spi_ui(0, 0, mosi)
        await ClockCycles(dut.clk, half_cycles)  # setup while SCLK low
        dut.ui_in.value = _spi_ui(0, 1, mosi)  # rising edge — sample MISO
        await ClockCycles(dut.clk, 2)
        miso_bits.append(spi_miso_bit(int(dut.uo_out.value)))
        await ClockCycles(dut.clk, half_cycles - 2)
        dut.ui_in.value = _spi_ui(0, 0, mosi)  # falling edge
        await ClockCycles(dut.clk, half_cycles)
    await spi_idle(dut)
    await ClockCycles(dut.clk, half_cycles * 2)
    return bits_to_byte_msb(miso_bits)


async def sample_io(dut) -> dict:
    uo = int(dut.uo_out.value)
    ui = int(dut.ui_in.value)
    return {
        "ui_in": ui,
        "uo_out": uo,
        "wire_rx": wire_rx_bit(ui),
        **status_bits(uo),
    }


# Matches src/project.v DEFAULT_BIT_DIV (Timing bit_tick).
BIT_CYCLES = 434
# E0 samples once per bit_tick when it alone owns PM; hold one period per bit.
# Inter-byte gaps let E0 finish order/md mem work (and E3 ack TX) before the
# next frame. Phase: start push from idle-high after a few bit periods.
HOST_BIT_CYCLES = BIT_CYCLES
ECHO_BIT_CYCLES = BIT_CYCLES


async def push_byte_msb(dut, value: int, cycles_per_bit: int = HOST_BIT_CYCLES):
    """UART-ish frame: start(0)*2, 8 data MSB-first, stop(1).

    Start*2 matches E0 align TICK + skip TICK + first sample TICK: sample
    lands in [2T,3T] = first data bit for any bit_tick phase.
    """
    await set_wire_rx(dut, 0)  # start bit (wide for tick align + skip)
    await ClockCycles(dut.clk, cycles_per_bit * 2)
    for i in range(7, -1, -1):
        await set_wire_rx(dut, (value >> i) & 1)
        await ClockCycles(dut.clk, cycles_per_bit)
    await set_wire_rx(dut, 1)  # stop / idle
    await ClockCycles(dut.clk, cycles_per_bit)


async def push_bytes(
    dut,
    data: bytes,
    cycles_per_bit: int = HOST_BIT_CYCLES,
    gap_bits: int = 20,
):
    """Push framed bytes; long idle-high gaps so E3 can finish ack TX (8 * BIT_TICK)."""
    for b in data:
        await push_byte_msb(dut, b, cycles_per_bit)
        await set_wire_rx(dut, 1)
        await ClockCycles(dut.clk, BIT_CYCLES * gap_bits)


def peek_sram_byte(dut, addr: int) -> int:
    """Read one byte from the behavioural SRAM model (RTL sim only)."""
    if not is_rtl_hierarchy(dut):
        raise RuntimeError("peek_sram_byte requires RTL hierarchy (not GL)")
    mem = dut.user_project.u_mem.sram.i_SRAM_1P_behavioral_bm_bist.memory
    word = int(mem[addr >> 2].value)
    return (word >> (8 * (addr & 3))) & 0xFF


def peek_sram_bytes(dut, addr: int, n: int) -> bytes:
    return bytes(peek_sram_byte(dut, addr + i) for i in range(n))


def assert_no_engine_fault(dut, *idxs: int) -> None:
    """Skip under GL where engine handles are flattened away."""
    for i in idxs:
        e = eng(dut, i)
        if e is not None:
            assert int(e.fault.value) == 0, f"E{i} faulted"


async def capture_tx_bits(dut, nbits: int, cycles_per_bit: int = BIT_CYCLES) -> list[int]:
    bits = []
    for _ in range(nbits):
        await ClockCycles(dut.clk, cycles_per_bit // 2)
        bits.append(wire_tx_bit(int(dut.uo_out.value)))
        await ClockCycles(dut.clk, cycles_per_bit - cycles_per_bit // 2)
    return bits


def bits_to_byte_msb(bits: list[int]) -> int:
    v = 0
    for b in bits[:8]:
        v = (v << 1) | (b & 1)
    return v


async def recv_byte_msb(
    dut,
    cycles_per_bit: int = BIT_CYCLES,
    timeout_bits: int = 80,
) -> int:
    """Wait for UART-ish start (high->low on TX), sample 8 data bits MSB-first.

    Chip TX uses a 2-tick start. Oversample at 8 times from the falling edge and
    take the mid-sample of bit-times 2..9 (first data through last data).
    Arm this before push returns so the real start edge is not missed.
    """
    saw_high = False
    for _ in range(timeout_bits * cycles_per_bit):
        level = wire_tx_bit(int(dut.uo_out.value))
        if not saw_high:
            if level == 1:
                saw_high = True
            await ClockCycles(dut.clk, 1)
            continue
        if level == 0:
            break
        await ClockCycles(dut.clk, 1)
    else:
        raise TimeoutError("recv_byte_msb: no TX start bit")

    osr = 8
    step = max(1, cycles_per_bit // osr)
    n = 12 * osr
    samples = []
    for _ in range(n):
        samples.append(wire_tx_bit(int(dut.uo_out.value)))
        await ClockCycles(dut.clk, step)

    bits = []
    for bi in range(2, 10):
        mid = bi * osr + osr // 2
        bits.append(samples[mid] if mid < len(samples) else 0)
    return bits_to_byte_msb(bits)


def _insn(word: int) -> bytes:
    return bytes((word & 0xFF, (word >> 8) & 0xFF))


def make_rx_tx_loopback_image() -> bytes:
    """E0 (P=CH0 RX): GET->ST scratch; E3 (P=CH1 TX): LD->PUT. Near JMP absolute PC.

    Scratch byte at 0xF0. After LOAD, drive ui_in[7] and watch uo_out[7].
    """
    img = bytearray(512)
    img[0:2] = b"JS"
    img[2] = 1
    img[3] = 0
    img[4] = 512 & 0xFF
    img[5] = (512 >> 8) & 0xFF
    img[6] = crc8(bytes(img[0:6]))
    img[7] = 4

    # descriptors: entry_pc_lo/hi, channel_P, pad
    img[0x08:0x0C] = bytes((0x40, 0x00, 0x00, 0x00))  # E0 @0x40 P=0
    img[0x0C:0x10] = bytes((0x60, 0x00, 0x00, 0x00))  # E1 HALT
    img[0x10:0x14] = bytes((0x62, 0x00, 0x00, 0x00))  # E2 HALT
    img[0x14:0x18] = bytes((0x50, 0x00, 0x01, 0x00))  # E3 @0x50 P=1

    # E0 @0x40: PM_GET; MOV X,ISR; ST 0xF0; JMP 0x40
    e0 = _insn(0xC200) + _insn(0x9003) + _insn(0xD1F0) + _insn(0x0040)
    img[0x40 : 0x40 + len(e0)] = e0

    # E3 @0x50: LD 0xF0; MOV OSR,X; PM_PUT; JMP 0x50
    e3 = _insn(0xD0F0) + _insn(0x9200) + _insn(0xC300) + _insn(0x0050)
    img[0x50 : 0x50 + len(e3)] = e3

    # E1/E2 HALT
    img[0x60:0x62] = _insn(0x7000)
    img[0x62:0x64] = _insn(0x7000)
    return bytes(img)


async def load_image(dut, image: bytes):
    """Host LOAD handshake: req, stream bytes with stb, then done."""
    # load_req=1
    dut.ui_in.value = 0b001  # bit0 req
    await ClockCycles(dut.clk, 2)
    assert int(dut.uo_out.value) & 0x1 == 1, "expected load_ack"

    for b in image:
        while int(dut.uo_out.value) & 0x8:  # busy
            await ClockCycles(dut.clk, 1)
        dut.uio_in.value = b
        # stb rising while ack and not busy
        dut.ui_in.value = 0b001  # req, stb=0
        await RisingEdge(dut.clk)
        dut.ui_in.value = 0b101  # req + stb
        await RisingEdge(dut.clk)
        dut.ui_in.value = 0b001  # stb low
        await RisingEdge(dut.clk)

    while int(dut.uo_out.value) & 0x8:
        await ClockCycles(dut.clk, 1)

    # load_done with req still high
    dut.ui_in.value = 0b011  # req + done
    await ClockCycles(dut.clk, 2)
    dut.ui_in.value = 0b001

    # Wait for run_ready or load_err (not busy)
    for _ in range(64):
        await ClockCycles(dut.clk, 1)
        status = int(dut.uo_out.value)
        if status & 0x8:
            continue
        if status & 0x6:  # run_ready or load_err
            return status
    raise TimeoutError("load did not complete")


@cocotb.test()
async def test_reset_idle(dut):
    clock = Clock(dut.clk, 20, unit="ns")  # 50 MHz
    cocotb.start_soon(clock.start())
    await reset_dut(dut)
    assert int(dut.uo_out.value) == 0
    assert int(dut.uio_oe.value) == 0


@cocotb.test()
async def test_load_good_image(dut):
    clock = Clock(dut.clk, 20, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    img = make_image(payload=b"\x00" * 8, n_engines=4)
    status = await load_image(dut, img)
    assert status & 0x2, f"expected run_ready, status={status:#x}"
    assert not (status & 0x4), "unexpected load_err"


@cocotb.test()
async def test_load_bad_magic(dut):
    clock = Clock(dut.clk, 20, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    img = bytearray(make_image())
    img[0] = 0x00
    img[6] = crc8(bytes(img[0:6]))
    status = await load_image(dut, bytes(img))
    assert status & 0x4, f"expected load_err, status={status:#x}"
    assert not (status & 0x2), "run_ready should stay low"


@cocotb.test()
async def test_load_golden_bin(dut):
    """Load protocols/uart_request_response/uart_request_response.bin produced by the compiler."""
    from pathlib import Path

    clock = Clock(dut.clk, 20, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    golden = (
        Path(__file__).resolve().parents[1]
        / "protocols"
        / "uart_request_response"
        / "uart_request_response.bin"
    )
    img = golden.read_bytes()
    assert img[:2] == b"JS"
    status = await load_image(dut, img)
    assert status & 0x2, f"expected run_ready for golden, status={status:#x}"
    assert not (status & 0x4)
    # uart_request_response → lib_log banner on E3 (loops); E0–E2 HALT
    await ClockCycles(dut.clk, 400)
    if is_rtl_hierarchy(dut):
        assert int(dut.user_project.u_eng0.halted.value) == 1
        assert int(dut.user_project.u_eng1.halted.value) == 1
        assert int(dut.user_project.u_eng2.halted.value) == 1
        assert int(dut.user_project.u_eng3.halted.value) == 0, "E3 log banner should run"
    # Banner eventually drives start bits; wait for a low on TX
    saw_low = False
    for _ in range(BIT_CYCLES * 40):
        if ((int(dut.uo_out.value) >> 7) & 1) == 0:
            saw_low = True
            break
        await ClockCycles(dut.clk, 1)
    assert saw_low, "expected UART start bit from log banner on wire_tx"


@cocotb.test()
async def test_load_all_protocol_bins(dut):
    """Every protocols/*/*.bin must LOAD with run_ready (v1 compiler images)."""
    from pathlib import Path

    clock = Clock(dut.clk, 20, unit="ns")
    cocotb.start_soon(clock.start())

    proto_dir = Path(__file__).resolve().parents[1] / "protocols"
    bins = sorted(proto_dir.glob("*/*.bin"))
    assert bins, f"no .bin files under {proto_dir}/*/"

    for path in bins:
        await reset_dut(dut)
        img = path.read_bytes()
        assert img[:2] == b"JS", f"{path.name}: bad magic"
        status = await load_image(dut, img)
        assert status & 0x2, f"{path.name}: expected run_ready, status={status:#x}"
        assert not (status & 0x4), f"{path.name}: unexpected load_err"


@cocotb.test()
async def test_isa_pm_put_tx(dut):
    """E0: SET X,1; MOV OSR,X; PM_PUT; HALT - with P=1 drives uo[7]."""
    clock = Clock(dut.clk, 20, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    # Build 512-image with header + one program at 0x40
    img = bytearray(512)
    img[0:2] = b"JS"
    img[2] = 1
    img[3] = 0
    img[4] = 0x00
    img[5] = 0x02  # length 512
    img[6] = crc8(bytes(img[0:6]))
    img[7] = 1  # N=1 only E0
    # E0 descriptor: entry 0x40, P=1
    img[8] = 0x40
    img[9] = 0x00
    img[10] = 0x01
    img[11] = 0x00
    # Code at 0x40 (LE halfwords):
    # SET X,1  = 0x8001 -> 01 80
    # MOV OSR,X = 0x9200 -> 00 92
    # PM_PUT    = 0xC300 -> 00 C3
    # HALT      = 0x7000 -> 00 70
    code = bytes([0x01, 0x80, 0x00, 0x92, 0x00, 0xC3, 0x00, 0x70])
    img[0x40 : 0x40 + len(code)] = code

    status = await load_image(dut, bytes(img))
    assert status & 0x2, f"run_ready expected, {status:#x}"
    await ClockCycles(dut.clk, 400)
    eng0 = eng(dut, 0)
    if eng0 is not None:
        assert int(eng0.fault.value) == 0, "engine faulted"
        assert int(eng0.halted.value) == 1
    assert (int(dut.uo_out.value) >> 7) & 1 == 1, f"expected wire_tx high, uo={int(dut.uo_out.value):#x}"


@cocotb.test()
async def test_order_stream(dut):
    """Push MD/order byte stream; validate order_count and ack 0xA0 on TX."""
    from pathlib import Path

    clock = Clock(dut.clk, 20, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    path = (
        Path(__file__).resolve().parents[1]
        / "protocols"
        / "market_order_toy"
        / "market_order_toy.bin"
    )
    img = path.read_bytes()
    status = await load_image(dut, img)
    assert status & 0x2, f"run_ready expected, {status:#x}"

    # Idle line high between bytes (UART-like); engines sample only on BIT_TICK windows we drive
    await set_wire_rx(dut, 1)
    await ClockCycles(dut.clk, BIT_CYCLES * 2)

    # Stream: two MD ticks (0x10), two orders (0x20)
    await push_bytes(dut, bytes([0x10, 0x10, 0x20, 0x20]), gap_bits=20)
    # Allow E3 to finish the last ack TX (8 bits + slack)
    await ClockCycles(dut.clk, BIT_CYCLES * 24)

    if not is_rtl_hierarchy(dut):
        # GL: mailbox SRAM peeks unavailable; pin-level smoke only.
        dut._log.info("GL: skip mailbox counters; run_ready already checked")
        return

    order_count = peek_sram_byte(dut, 0x3C8)
    md_count = peek_sram_byte(dut, 0x3C9)
    seen = peek_sram_byte(dut, 0x3CA)
    ack_flag = peek_sram_byte(dut, 0x3C4)
    dut._log.info(
        "stream counts order=%d md=%d seen=%d ack_flag=%d",
        order_count,
        md_count,
        seen,
        ack_flag,
    )
    assert order_count == 2, f"expected 2 orders, got {order_count}"
    assert md_count == 2, f"expected 2 md ticks, got {md_count}"
    assert seen == 1, f"expected ORD_SEEN sticky, got {seen}"
    assert_no_engine_fault(dut, 0, 3)
    # E3 should have drained at least one ack (flag cleared after TX)
    assert ack_flag == 0, f"expected ACK_FLAG cleared after TX, got {ack_flag}"


@cocotb.test()
async def test_apple_trigger_stream(dut):
    """Feed apple_stream.txt; chip fires BUY 100 APPLE 120 on matching sell."""
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "tools"))
    from apple_stream_codec import encode_file, reference_match

    clock = Clock(dut.clk, 20, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    stream_path = root / "protocols" / "market_order_toy" / "apple_stream.txt"
    expect = reference_match(stream_path)
    assert expect is not None, "golden reference did not fire"
    wire = encode_file(stream_path)
    dut._log.info("apple wire bytes (%d): %s", len(wire), list(wire))

    status = await load_image(
        dut, (root / "protocols" / "market_order_toy" / "market_order_toy.bin").read_bytes()
    )
    assert status & 0x2, f"run_ready expected, {status:#x}"

    await set_wire_rx(dut, 1)
    await ClockCycles(dut.clk, BIT_CYCLES * 4)
    await push_bytes(dut, wire, gap_bits=24)
    await ClockCycles(dut.clk, BIT_CYCLES * 40)

    if not is_rtl_hierarchy(dut):
        dut._log.info("GL: skip apple mailbox/text peeks after stream push")
        return

    fire = peek_sram_byte(dut, 0x3DB)
    armed = peek_sram_byte(dut, 0x3D0)
    fault0 = int(dut.user_project.u_eng0.fault.value)
    out = peek_sram_bytes(dut, 0x0C00, 20)
    text = out.split(b"\0", 1)[0].decode("ascii", errors="replace")
    dut._log.info(
        "apple fire=%d armed=%d fault=%d out=%r", fire, armed, fault0, text
    )
    assert fault0 == 0, "E0 faulted"
    assert armed == 1, f"trigger should be armed, got {armed}"
    assert fire >= 1, f"expected match fire, fire_count={fire}"
    assert text.strip() == "BUY 100 APPLE 120", f"chip out {text!r}"
    dut._log.info("CHIP OUT: %s", text.strip())


@cocotb.test()
async def test_uart_echo_mailbox(dut):
    """Push bytes on RX; check echo mailbox then flag clear after TX."""
    from pathlib import Path

    if not is_rtl_hierarchy(dut):
        # Needs mailbox peeks + bit_tick sync; covered by RTL and hello TX path.
        return

    clock = Clock(dut.clk, 20, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)
    root = Path(__file__).resolve().parents[1]
    status = await load_image(
        dut, (root / "protocols" / "uart_echo" / "uart_echo.bin").read_bytes()
    )
    assert status & 0x2
    await set_wire_rx(dut, 1)
    await ClockCycles(dut.clk, BIT_CYCLES * 4)
    bit_tick = dut.user_project.bit_tick
    for b in (0x10, 0x48, 0x65, 0x6C):
        for _ in range(BIT_CYCLES * 2):
            await ClockCycles(dut.clk, 1)
            if int(bit_tick.value) == 1:
                break
        await ClockCycles(dut.clk, 50)
        await push_byte_msb(dut, b, ECHO_BIT_CYCLES)
        await set_wire_rx(dut, 1)
        saw = False
        for _ in range(BIT_CYCLES * 80):
            fl = peek_sram_byte(dut, 0x3C4)
            if fl == 1:
                saw = True
            if saw and fl == 0:
                break
            await ClockCycles(dut.clk, 1)
        got = peek_sram_byte(dut, 0x3C5)
        fl = peek_sram_byte(dut, 0x3C4)
        f0 = int(dut.user_project.u_eng0.fault.value)
        f3 = int(dut.user_project.u_eng3.fault.value)
        dut._log.info(
            "push %#x mailbox %#x flag=%d saw=%d fault0=%d fault3=%d",
            b, got, fl, int(saw), f0, f3,
        )
        assert f0 == 0 and f3 == 0 and saw and fl == 0, (
            f"saw={saw} flag={fl} fault0={f0} fault3={f3}"
        )
        assert got == b, f"mailbox {got:#x} != {b:#x}"
        await set_wire_rx(dut, 1)
        await ClockCycles(dut.clk, BIT_CYCLES * 16)


@cocotb.test()
async def test_uart_hello_world(dut):
    """Push 'Hello World' on RX; expect the same bytes echoed on TX."""
    from pathlib import Path

    clock = Clock(dut.clk, 20, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    path = Path(__file__).resolve().parents[1] / "protocols" / "uart_echo" / "uart_echo.bin"
    img = path.read_bytes()
    assert img[:2] == b"JS"
    status = await load_image(dut, img)
    assert status & 0x2, f"run_ready expected, {status:#x}"
    assert not (status & 0x4)

    msg = b"Hello World"
    await set_wire_rx(dut, 1)
    await ClockCycles(dut.clk, BIT_CYCLES * 4)

    if not is_rtl_hierarchy(dut):
        # GL: full echo needs mailbox wait + bit_tick sync; pin LOAD already OK.
        dut._log.info("GL: skip multi-byte echo (mailbox/bit_tick RTL helpers)")
        return

    got = bytearray()
    bit_tick = dut.user_project.bit_tick
    for b in msg:
        # Sync host start to a fixed bit_tick phase so edge RX is repeatable
        for _ in range(BIT_CYCLES * 2):
            await ClockCycles(dut.clk, 1)
            if int(bit_tick.value) == 1:
                break
        await ClockCycles(dut.clk, 50)  # fixed offset into the bit period
        # Recv must arm before push returns - E3 often starts TX during RX stop.
        recv_task = cocotb.start_soon(recv_byte_msb(dut, ECHO_BIT_CYCLES))
        await ClockCycles(dut.clk, 4)
        await push_byte_msb(dut, b, ECHO_BIT_CYCLES)
        await set_wire_rx(dut, 1)
        # Wait until echo TX finishes (flag raised then cleared)
        saw = False
        for _ in range(BIT_CYCLES * 80):
            fl = peek_sram_byte(dut, 0x3C4)
            if fl == 1:
                saw = True
            if saw and fl == 0:
                break
            await ClockCycles(dut.clk, 1)
        rb = await recv_task
        mb = peek_sram_byte(dut, 0x3C5)
        dut._log.info(
            "byte exp=%r/%#x tx=%r/%#x mailbox=%r/%#x saw=%d",
            chr(b), b, chr(rb) if 32 <= rb < 127 else "?", rb,
            chr(mb) if 32 <= mb < 127 else "?", mb, int(saw),
        )
        got.append(rb)
        await set_wire_rx(dut, 1)
        await ClockCycles(dut.clk, BIT_CYCLES * 16)

    text = bytes(got)
    dut._log.info("uart echo got %r", text)
    assert_no_engine_fault(dut, 0, 3)
    assert text == msg, f"expected {msg!r}, got {text!r}"


@cocotb.test()
async def test_log_banner_uart(dut):
    """Inactive-protocol style image: lib_log uart_banner on E3 TX."""
    from pathlib import Path

    clock = Clock(dut.clk, 20, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    root = Path(__file__).resolve().parents[1]
    # i2c_skeleton is short message; proves log path
    path = root / "protocols" / "i2c_skeleton" / "i2c_skeleton.bin"
    img = path.read_bytes()
    assert img[:2] == b"JS"
    status = await load_image(dut, img)
    assert status & 0x2, f"run_ready expected, {status:#x}"

    await set_wire_rx(dut, 1)
    # Banner loops; sync to one full line
    expect = b"i2c_skeleton\n"
    got = bytearray()
    for _ in expect:
        b = await recv_byte_msb(dut)
        got.append(b)
    dut._log.info("log banner RX %r", bytes(got))
    assert bytes(got) == expect, f"got {bytes(got)!r} want {expect!r}"


@cocotb.test()
async def test_spi_slave_echo_byte(dut):
    """SPI mode-0: host TX byte on MOSI, then clock out the same byte on MISO."""
    from pathlib import Path

    clock = Clock(dut.clk, 20, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    root = Path(__file__).resolve().parents[1]
    img = (root / "protocols" / "spi_echo" / "spi_echo.bin").read_bytes()
    assert img[:2] == b"JS"
    status = await load_image(dut, img)
    assert status & 0x2, f"run_ready expected, {status:#x}"
    assert not (status & 0x4)

    await spi_idle(dut)
    await ClockCycles(dut.clk, 200)

    payload = 0xA5
    # Frame 1: MOSI → mailbox (MISO ignored / likely 0)
    _ = await spi_host_xfer_byte(dut, payload)

    if is_rtl_hierarchy(dut):
        saw = False
        for _ in range(SPI_HALF_CYCLES * 40):
            if peek_sram_byte(dut, 0x3C4) == 1:
                saw = True
                break
            await ClockCycles(dut.clk, 1)
        mb = peek_sram_byte(dut, 0x3C5)
        dut._log.info("SPI RX mailbox %#x flag_seen=%s", mb, saw)
        assert saw, "expected mailbox flag after MOSI frame"
        assert mb == payload, f"mailbox {mb:#x} != {payload:#x}"
        assert_no_engine_fault(dut, 0)
    else:
        dut._log.info("GL: skip mailbox peek; still check MISO echo frame")
        await ClockCycles(dut.clk, SPI_HALF_CYCLES * 20)

    # Frame 2: clock out echoed byte on MISO
    got = await spi_host_xfer_byte(dut, 0x00)
    dut._log.info("SPI echo MOSI=%#x MISO=%#x", payload, got)
    assert got == payload, f"expected MISO {payload:#x}, got {got:#x}"
    if is_rtl_hierarchy(dut):
        assert_no_engine_fault(dut, 0)
        assert peek_sram_byte(dut, 0x3C4) == 0, "flag should clear after TX frame"


@cocotb.test()
async def test_io_rx_tx_loopback(dut):
    """After LOAD, drive wire_rx (ui_in[7]) and observe wire_tx (uo_out[7]) follow."""
    clock = Clock(dut.clk, 20, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    status = await load_image(dut, make_rx_tx_loopback_image())
    assert status & 0x2, f"expected run_ready, status={status:#x}"
    assert not (status & 0x4)

    # Leave LOAD pins; only wire_rx matters in RUN
    await set_wire_rx(dut, 0)
    await ClockCycles(dut.clk, 800)
    s0 = await sample_io(dut)
    dut._log.info("rx=0 sample %s", s0)
    assert s0["run_ready"] == 1
    assert s0["wire_rx"] == 0
    assert s0["wire_tx"] == 0, f"TX should follow RX low, got {s0}"

    await set_wire_rx(dut, 1)
    await ClockCycles(dut.clk, 800)
    s1 = await sample_io(dut)
    dut._log.info("rx=1 sample %s", s1)
    assert s1["wire_rx"] == 1
    assert s1["wire_tx"] == 1, f"TX should follow RX high, got {s1}"

    await set_wire_rx(dut, 0)
    await ClockCycles(dut.clk, 800)
    s2 = await sample_io(dut)
    dut._log.info("rx=0 again sample %s", s2)
    assert s2["wire_tx"] == 0, f"TX should return low, got {s2}"
