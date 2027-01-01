# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""lap_timer against its Python reference, clock by clock."""
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

from model.lap_timer import LapTimer


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def same_as_the_model(dut):
    """Races with an early, a late and no mark, and another racer at any time."""
    rng, model, results = random.Random(1), LapTimer(), set()
    dut.rst_n.value = 0
    dut.clear.value = dut.start.value = dut.mark_async.value = 0
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    for _ in range(3):
        await FallingEdge(dut.clk)
    dut.rst_n.value = 1

    async def step(start, mark):
        clear = rng.random() < 0.001
        dut.start.value, dut.mark_async.value, dut.clear.value = start, mark, clear
        model.step(start, mark, clear)
        await FallingEdge(dut.clk)
        assert dut.clocks.value == model.clocks
        results.add(model.clocks)

    for _ in range(600):
        length, mark = rng.randrange(1, 400), rng.randrange(1, 400)
        for clock in range(length):
            await step(1, int(clock >= mark))
        for clock in range(rng.choice([1, 2, 3, 8])):       # Also shorter than in the chip
            await step(0, int(clock < 1 and length > mark))
    assert 0 in results and max(results) > 200 and len(results) > 100
