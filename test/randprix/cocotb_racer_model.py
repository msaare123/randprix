# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""The Verilog racer must behave like the Python mock ring."""
import cocotb
import numpy as np
from cocotb.triggers import FallingEdge, Timer

from model.mock_ring import RING, Racer
from model.trim_dec import trim_dec
from racer_mock import load


async def clear(dut):
    dut.start.value = 0
    dut.clr.value = 1
    await Timer(20, "ns")
    dut.clr.value = 0
    await Timer(20, "ns")
    assert dut.laps.value == 0


async def races(dut, n):
    laps, winner = [], []
    for _ in range(n):
        await clear(dut)
        dut.start.value = 1
        await FallingEdge(dut.running)
        await Timer(20, "ns")
        laps.append(int(dut.laps.value))
        winner.append(int(dut.winner.value))
    return np.array(laps), np.array(winner)


@cocotb.test(timeout_time=100, timeout_unit="ms")
@cocotb.parametrize(
    (("mismatch", "corner", "noise", "flicker"),
     [(3.0, "typical", 0.5, 0.0), (-3.0, "typical", 1.0, 0.0), (-8.0, "slow", 2.0, 0.0),
      (8.0, "fast", 0.5, 0.0), (6.0, "typical", 0.5, 0.3)]))
async def mean_and_spread(dut, mismatch, corner, noise, flicker):
    dut.sel.value = 0
    racer = Racer(offset_ps=mismatch, lap_ps=RING["lap_ps"][corner], noise_ps=noise, flicker_ps=flicker)
    load(dut, racer, seed=7)
    laps, winner = await races(dut, 600)
    want = racer.walk(mismatch, 20_000, np.random.default_rng(1)).laps
    # Four standard errors
    assert abs(laps.mean() - want.mean()) < 4 * want.std() / len(laps) ** 0.5
    assert abs(laps.std() / want.std() - 1) < 4 / (2 * len(laps)) ** 0.5
    assert (winner == (mismatch > 0)).all()


@cocotb.test(timeout_time=100, timeout_unit="ms")
@cocotb.parametrize(miss_bit=[0, 1])
async def last_lap_is_lost(dut, miss_bit):
    dut.sel.value = 0
    load(dut, Racer(offset_ps=15.0, noise_ps=4.0, miss_laps=0.4, miss_bit=miss_bit), seed=3)
    laps, _ = await races(dut, 3000)
    # 40% of half of the races move from one parity to the other
    want = 0.7 if miss_bit else 0.3
    assert abs((laps & 1).mean() - want) < 4 * 0.5 / len(laps) ** 0.5
    assert abs((laps >> 1 & 1).mean() - 0.5) < 4 * 0.5 / len(laps) ** 0.5


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def trim_adds_up(dut):
    rng = np.random.default_rng(5)
    racer = Racer.sample(rng)
    load(dut, racer)
    codes = [(4, 3, 0xFFFF), (-4, -3, 0), *((0, 0, 1 << i) for i in range(16))]
    codes += [(int(rng.integers(-4, 5)), int(rng.integers(-3, 4)), int(rng.integers(1 << 16)))
              for _ in range(100)]
    for code in codes:
        await clear(dut)
        dut.sel.value = trim_dec(*code)
        await Timer(1, "ns")
        dut.start.value = 1
        await Timer(1, "ns")
        # The choice values are rounded to 1 fs
        assert abs(dut.mismatch_ps.value - racer.mismatch(*code)) < 0.01


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def lap_time_and_counter(dut):
    # A balanced ring without noise never stops, so the laps show the time
    dut.sel.value = 0
    load(dut, Racer(noise_ps=0.0))
    await clear(dut)
    dut.start.value = 1
    await Timer(4.07 * 1000.5, "ns", round_mode="round")
    assert dut.laps.value == 1000
    assert dut.mon.value == (1000 >> 7) & 1
    # Clearing in the middle of a race leaves nothing behind
    await clear(dut)
    await Timer(100, "ns")
    assert dut.laps.value == 0 and dut.running.value == 0
