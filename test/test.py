# SPDX-FileCopyrightText: © 2024 Tiny Tapeout / 2025 JaneSt
# SPDX-License-Identifier: Apache-2.0

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge


# Demo program: count up on MMIO GPIO at 0x80000000
#   lui x1, 0x80000
#   addi x2, x0, 0
# loop:
#   addi x2, x2, 1
#   sw x2, 0(x1)
#   jal x0, -8
COUNTER_PROG = [
    0x800000B7,
    0x00000113,
    0x00110113,
    0x0020A023,
    0xFF9FF06F,
]


async def host_load_program(dut, words):
    """Load little-endian words via PROG_EN / PROG_WR / uio_in."""
    dut.ui_in.value = 0x01  # PROG_EN
    dut.uio_in.value = 0
    await ClockCycles(dut.clk, 2)

    # Clear load address
    dut.ui_in.value = 0x05  # PROG_EN | PROG_RST
    await ClockCycles(dut.clk, 2)
    dut.ui_in.value = 0x01  # PROG_EN
    await ClockCycles(dut.clk, 1)

    for word in words:
        for byte_i in range(4):
            dut.uio_in.value = (word >> (8 * byte_i)) & 0xFF
            await RisingEdge(dut.clk)
            dut.ui_in.value = 0x03  # PROG_EN | PROG_WR
            await RisingEdge(dut.clk)
            dut.ui_in.value = 0x01  # PROG_EN, WR low
            await RisingEdge(dut.clk)

    dut.uio_in.value = 0
    dut.ui_in.value = 0x01  # stay in prog until caller releases
    await ClockCycles(dut.clk, 2)


@cocotb.test()
async def test_picorv32_counter(dut):
    dut._log.info("Start PicoRV32 counter demo")

    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())

    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 5)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 2)

    await host_load_program(dut, COUNTER_PROG)

    # Release PROG_EN so the CPU runs from address 0
    dut.ui_in.value = 0
    dut.uio_in.value = 0

    # Wait for the counter loop to advance GPIO several times
    seen = set()
    for _ in range(500):
        await RisingEdge(dut.clk)
        val = int(dut.uo_out.value)
        seen.add(val)
        if len(seen) >= 4:
            break

    dut._log.info(f"GPIO values observed: {sorted(seen)}")
    assert len(seen) >= 4, f"expected counting GPIO activity, got {seen}"
    assert max(seen) >= 3, f"counter did not advance enough: {seen}"
