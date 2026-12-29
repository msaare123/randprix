# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""A whole channel with the simulated racer."""
import random

import cocotb
import numpy as np
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge

from model.mock_ring import RING, Racer
from racer_mock import load


async def reset(dut, tmax=200, trim=(0, 0, 0)):
    dut.rst_n.value = 0
    dut.run.value = 0
    dut.tmax.value = tmax
    dut.s_valid.value = 0
    dut.m_ready.value = 1
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    for _ in range(3):
        await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    assert trim_in_use(dut) == (0, 0, 0)
    cocotb.start_soon(trim_is_steady(dut))
    await set_trim(dut, *trim)


def trim_in_use(dut):
    return (dut.trim_coarse.value.to_signed(), dut.trim_medium.value.to_signed(),
            int(dut.trim_choice.value))


async def set_trim(dut, coarse, medium, choice):
    dut.s_coarse.value = coarse
    dut.s_medium.value = medium
    dut.s_choice.value = choice
    dut.s_valid.value = 1
    while not dut.s_ready.value:
        await FallingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.s_valid.value = 0
    assert trim_in_use(dut) == (coarse, medium, choice)


async def trim_is_steady(dut):
    """In every test: the select bits change only while start is 0 and clr is 1."""
    while True:
        await dut.sel.value_change
        await ReadOnly()
        assert dut.start.value == 0 and dut.clr.value == 1


async def result(dut, wait=0):
    """(laps, winner, timeout) of the next race, checked against the ring itself.

    wait    clocks before the result is taken
    """
    dut.m_ready.value = 0
    while not dut.m_valid.value:
        await FallingEdge(dut.clk)

    def fields():
        return int(dut.m_laps.value), int(dut.m_winner.value), int(dut.m_timeout.value)

    laps, winner, late = first = fields()
    if not late:
        assert dut.racer_inst.running.value == 0, "captured while the ring was running"
        assert laps == dut.racer_inst.count.value
        assert winner == dut.racer_inst.winner.value
    for _ in range(wait):
        await FallingEdge(dut.clk)
        assert dut.m_valid.value == 1 and fields() == first
    dut.m_ready.value = 1
    await FallingEdge(dut.clk)
    dut.m_ready.value = 0
    assert dut.m_valid.value == 0
    return laps, winner, late


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def laps_and_bit(dut):
    """The right lap count and a balanced laps[1], with a slow receiver."""
    await reset(dut, trim=(-1, 1, 0))
    # 20 - 28 + 5 = -3 ps per lap
    load(dut.racer_inst, Racer(offset_ps=20.0, noise_ps=1.0), seed=11)
    rng, ones = random.Random(4), 0
    dut.run.value = 1
    for _ in range(300):
        laps, winner, late = await result(dut, wait=rng.randrange(40))
        assert not late and winner == 0 and 500 < laps < 650
        ones += laps >> 1 & 1
    assert 100 < ones < 200


@cocotb.test(timeout_time=100, timeout_unit="ms")
@cocotb.parametrize(corner=["fast", "typical", "slow", 8, 4])
async def never_captures_a_moving_count(dut, corner):
    """Random lap times put the laps at random phases of clk. A number is a whole
    number of laps per clock, where wrong samples can repeat."""
    rng = random.Random(corner)
    nominal, spread = ((RING["lap_ps"][corner], 0.05) if isinstance(corner, str)
                       else (20_000 / corner, 0.02))
    await reset(dut)
    dut.run.value = 1
    for race in range(1500):
        lap = nominal * rng.uniform(1 - spread, 1 + spread)
        # From about 15 to 300 laps, ending on either side
        racer = Racer(offset_ps=rng.choice([-1, 1]) * lap / rng.uniform(40, 800), lap_ps=lap)
        load(dut.racer_inst, racer, seed=race + 1)
        laps, winner, late = await result(dut)
        assert not late and laps > 5 and winner == (racer.offset_ps > 0)


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def timeout_and_recovery(dut):
    await reset(dut, tmax=20)
    load(dut.racer_inst, Racer(offset_ps=0.0))
    dut.run.value = 1
    for wait in range(20):
        assert await result(dut, wait) == (0, 0, 1)
    load(dut.racer_inst, Racer(offset_ps=30.0))
    laps, winner, late = await result(dut)
    assert not late and winner == 1 and 50 < laps < 65


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def run_low_stops_the_ring(dut):
    await reset(dut)
    load(dut.racer_inst, Racer(offset_ps=3.0))
    dut.run.value = 1
    await RisingEdge(dut.start)
    for _ in range(50):
        await FallingEdge(dut.clk)
    dut.run.value = 0
    for _ in range(200):
        await FallingEdge(dut.clk)
        assert dut.racer_inst.running.value == 0 and dut.m_valid.value == 0
    dut.run.value = 1
    laps, _, late = await result(dut)
    assert not late and 500 < laps < 650


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def new_trim_is_used_in_the_next_race(dut):
    rng = random.Random(8)
    racer = Racer(offset_ps=20.0, choice_ps=np.linspace(-9, 9, 16))
    await reset(dut, tmax=20)
    load(dut.racer_inst, racer)
    dut.run.value = 1

    async def receiver():
        while True:
            await result(dut, wait=rng.randrange(10))

    cocotb.start_soon(receiver())
    for _ in range(100):
        code = rng.randint(-4, 4), rng.randint(-3, 3), rng.getrandbits(16)
        for _ in range(rng.randrange(100)):
            await FallingEdge(dut.clk)
        await set_trim(dut, *code)
        await RisingEdge(dut.start)
        await FallingEdge(dut.clk)
        assert abs(dut.racer_inst.mismatch_ps.value - racer.mismatch(*code)) < 0.01
