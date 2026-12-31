# SPDX-FileCopyrightText: © 2024 Tiny Tapeout / 2025 JaneSt
# SPDX-License-Identifier: Apache-2.0

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge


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
    """Load protocols/uart_request_response.bin produced by the compiler."""
    from pathlib import Path

    clock = Clock(dut.clk, 20, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    golden = Path(__file__).resolve().parents[1] / "protocols" / "uart_request_response.bin"
    img = golden.read_bytes()
    assert img[:2] == b"JS"
    status = await load_image(dut, img)
    assert status & 0x2, f"expected run_ready for golden, status={status:#x}"
    assert not (status & 0x4)
    # E0–E2 HALT; E3 demo drives wire_tx then HALTs
    await ClockCycles(dut.clk, 400)
    assert int(dut.user_project.u_eng0.halted.value) == 1
    assert int(dut.user_project.u_eng1.halted.value) == 1
    assert int(dut.user_project.u_eng2.halted.value) == 1
    assert int(dut.user_project.u_eng3.halted.value) == 1
    assert (int(dut.uo_out.value) >> 7) & 1 == 1, "golden E3 demo should drive wire_tx high"


@cocotb.test()
async def test_load_all_protocol_bins(dut):
    """Every protocols/*.bin must LOAD with run_ready (v1 compiler images)."""
    from pathlib import Path

    clock = Clock(dut.clk, 20, unit="ns")
    cocotb.start_soon(clock.start())

    proto_dir = Path(__file__).resolve().parents[1] / "protocols"
    bins = sorted(proto_dir.glob("*.bin"))
    assert bins, f"no .bin files in {proto_dir}"

    for path in bins:
        await reset_dut(dut)
        img = path.read_bytes()
        assert img[:2] == b"JS", f"{path.name}: bad magic"
        status = await load_image(dut, img)
        assert status & 0x2, f"{path.name}: expected run_ready, status={status:#x}"
        assert not (status & 0x4), f"{path.name}: unexpected load_err"


@cocotb.test()
async def test_isa_pm_put_tx(dut):
    """E0: SET X,1; MOV OSR,X; PM_PUT; HALT — with P=1 drives uo[7]."""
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
    eng0 = dut.user_project.u_eng0
    assert int(eng0.fault.value) == 0, "engine faulted"
    assert (int(dut.uo_out.value) >> 7) & 1 == 1, f"expected wire_tx high, uo={int(dut.uo_out.value):#x}"
    assert int(eng0.halted.value) == 1
