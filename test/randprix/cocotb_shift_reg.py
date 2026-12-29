# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""shift_reg against its Python reference, clock by clock."""
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly

from model.shift_reg import ShiftReg


async def reset(dut):
    dut.rst_n.value = 0
    dut.clear.value = 0
    dut.s_axis_tvalid.value = 0
    dut.m_axis_tready.value = 0
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    for _ in range(3):
        await FallingEdge(dut.clk)
    dut.rst_n.value = 1


async def push(dut, bits):
    for bit in bits:
        dut.s_axis_tdata.value = bit
        dut.s_axis_tvalid.value = 1
        await FallingEdge(dut.clk)
    dut.s_axis_tvalid.value = 0


async def read(dut):
    assert dut.m_axis_tvalid.value == 1
    data = int(dut.m_axis_tdata.value)
    dut.m_axis_tready.value = 1
    await FallingEdge(dut.clk)
    dut.m_axis_tready.value = 0
    return data


@cocotb.test(timeout_time=100, timeout_unit="ms")
@cocotb.parametrize(fill=[0.02, 0.3, 1.0], drain=[0.02, 0.5, 1.0])
async def same_as_the_model(dut, fill, drain):
    """Random traffic, with every kind of event in the same clock."""
    rng = random.Random(f"{fill} {drain}")
    await reset(dut)
    model, reads = ShiftReg(), 0
    for _ in range(10_000):
        clear, new, ready = rng.random() < 0.001, rng.random() < fill, rng.random() < drain
        bit = rng.getrandbits(1)
        dut.clear.value = clear
        dut.s_axis_tvalid.value = new
        dut.s_axis_tdata.value = bit
        dut.m_axis_tready.value = ready
        await ReadOnly()

        valid = model.valid and not clear
        assert dut.m_axis_tvalid.value == valid
        if valid:
            assert dut.m_axis_tdata.value == int("".join(map(str, model.bits)), 2)

        if valid and ready:
            model.read()
            reads += 1
        if new:
            model.push(bit)
        if clear:
            model.clear()
        await FallingEdge(dut.clk)
    assert reads > 10


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def valid_after_8_new_bits(dut):
    await reset(dut)
    for byte in (0b1011_0010, 0b0100_1101, 0xFF, 0x00):
        for n in range(8):
            assert dut.m_axis_tvalid.value == 0, n
            await push(dut, [byte >> (7 - n) & 1])
        assert await read(dut) == byte
    # Without new bits there is never a second read
    for _ in range(50):
        assert dut.m_axis_tvalid.value == 0
        await FallingEdge(dut.clk)


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def unread_bits_flow_through(dut):
    await reset(dut)
    await push(dut, [1] * 100 + [0, 1, 1, 0, 0, 1, 0, 1])
    assert await read(dut) == 0b0110_0101


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def clear_starts_again(dut):
    await reset(dut)
    await push(dut, [1] * 8)
    dut.clear.value = 1
    await ReadOnly()
    assert dut.m_axis_tvalid.value == 0       # In the same clock
    await FallingEdge(dut.clk)
    await push(dut, [1] * 10)           # Not counted while clear is 1
    dut.clear.value = 0
    for _ in range(8):
        assert dut.m_axis_tvalid.value == 0
        await push(dut, [0])
    assert await read(dut) == 0
