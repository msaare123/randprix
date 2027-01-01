# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""byte_fifo against its Python reference, clock by clock."""
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly

from model.byte_fifo import ByteFifo


@cocotb.test(timeout_time=10, timeout_unit="ms")
@cocotb.parametrize(fill=[0.1, 0.5, 1.0], drain=[0.1, 0.5, 1.0])
async def same_as_the_model(dut, fill, drain):
    """Random traffic. Full, empty, and a clear in the same clock as everything else."""
    rng, model, seen = random.Random(f"{fill} {drain}"), ByteFifo(), set()
    dut.rst_n.value = 0
    dut.clear.value = dut.s_axis_tvalid.value = dut.m_axis_tready.value = 0
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    for _ in range(3):
        await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    for _ in range(10_000):
        clear, new, ready = rng.random() < 0.005, rng.random() < fill, rng.random() < drain
        byte = rng.getrandbits(8)
        dut.clear.value, dut.s_axis_tvalid.value, dut.m_axis_tready.value = clear, new, ready
        dut.s_axis_tdata.value = byte
        await ReadOnly()
        valid = model.level > 0 and not clear
        assert dut.m_axis_tvalid.value == valid and dut.level.value == model.level
        assert dut.s_axis_tready.value == (not model.full or ready)
        if valid:
            assert dut.m_axis_tdata.value == model.bytes[0]
        seen.add((model.full, model.level == 0, clear, new, ready))
        if valid and ready:
            model.read()
        if clear:
            model.clear()
        elif new and not model.full:
            model.push(byte)
        await FallingEdge(dut.clk)
    assert any(s[0] for s in seen) or drain >= fill
    assert any(s[1] for s in seen)
