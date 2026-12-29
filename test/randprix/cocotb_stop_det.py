# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""stop_det against its Python reference. Real laps are in cocotb_racer_ch.py."""
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

from model.stop_det import StopDet


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def same_as_the_model(dut):
    rng, model, seen = random.Random(2), StopDet(), 0
    dut.rst_n.value = 0
    dut.start.value = 1
    dut.laps_async.value = 21
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    for _ in range(8):
        await FallingEdge(dut.clk)
        assert dut.stopped.value == 0
    dut.rst_n.value = 1
    start, laps = 1, 21
    for _ in range(40_000):
        # Repeats, changes of one bit, zeros, and races that start and end
        laps = rng.choice([laps] * 9 + [0, laps ^ 1 << rng.randrange(5), rng.getrandbits(5)])
        start = start ^ (rng.random() < 0.05)
        dut.start.value = start
        dut.laps_async.value = laps
        want = model.clock(start, laps)
        await FallingEdge(dut.clk)
        assert dut.stopped.value == want
        seen += want
    assert 1000 < seen < 39_000
