# SPDX-FileCopyrightText: © 2024 Tiny Tapeout / 2025 JaneSt
# SPDX-License-Identifier: Apache-2.0

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles


@cocotb.test()
async def test_skeleton_idle(dut):
    """Skeleton top holds outputs low until real RTL lands."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())

    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 5)
    dut.rst_n.value = 1

    dut.ui_in.value = 0xAA
    dut.uio_in.value = 0x55
    await ClockCycles(dut.clk, 5)

    assert int(dut.uo_out.value) == 0
    assert int(dut.uio_out.value) == 0
    assert int(dut.uio_oe.value) == 0
