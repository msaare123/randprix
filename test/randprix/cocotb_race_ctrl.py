# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""race_ctrl clock by clock, with stop_det played by the test."""
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

RESET_TMAX = 200
TIMEOUT = 0, 0, 1        # laps, winner, timeout


def stop(dut, laps, winner=0):
    """The ring stops. Returns the result this must give."""
    dut.stopped.value = 1
    dut.laps.value = laps
    dut.winner.value = winner
    return laps, winner, 0


def result(dut):
    return int(dut.m_laps.value), int(dut.m_winner.value), int(dut.m_timeout.value)


async def reset(dut, run=1, ready=1):
    dut.rst_n.value = 0
    dut.run.value = run
    dut.tmax.value = RESET_TMAX
    dut.stopped.value = 0
    dut.laps.value = 0
    dut.winner.value = 0
    dut.s_valid.value = 0
    dut.m_ready.value = ready
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    for _ in range(3):
        await FallingEdge(dut.clk)
    dut.rst_n.value = 1


async def count(dut, signal, value):
    """Clocks until the signal has this value. The first one is the current clock."""
    n = 0
    while signal.value != value:
        n += 1
        await FallingEdge(dut.clk)
    return n


@cocotb.test(timeout_time=10, timeout_unit="us")
async def reset_without_a_clock(dut):
    dut.clk.value = 0
    dut.run.value = 1
    dut.stopped.value = 0
    dut.s_valid.value = 0
    dut.m_ready.value = 1
    dut.rst_n.value = 1
    await Timer(5, "ns")
    dut.rst_n.value = 0
    for _ in range(50):
        await Timer(20, "ns")
        assert dut.start.value == 0 and dut.clr.value == 1
        assert dut.m_valid.value == 0


@cocotb.test(timeout_time=10, timeout_unit="us")
async def reset_stops_a_race_at_once(dut):
    await reset(dut)
    await count(dut, dut.start, 1)
    await Timer(3, "ns")        # Not at a clock edge
    dut.rst_n.value = 0
    await Timer(1, "ns")
    assert dut.start.value == 0 and dut.clr.value == 1


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def state_timing(dut):
    rng = random.Random(1)
    await reset(dut)
    await count(dut, dut.start, 1)
    for _ in range(20):
        stop(dut, rng.randrange(1, 1 << 14), 1)     # A running count goes no further
        dut.stopped.value = 0
        await FallingEdge(dut.clk)
        assert dut.m_valid.value == 0 and result(dut) == (0, 0, 0)
        want = stop(dut, rng.randrange(1, 1 << 14), rng.getrandbits(1))
        await FallingEdge(dut.clk)
        # RESULT: one clock with a ready receiver. The ring is left alone in it
        assert dut.m_valid.value == 1 and result(dut) == want
        assert dut.start.value == 1 and dut.clr.value == 0
        await FallingEdge(dut.clk)
        # CLEAR: start low for 8 clocks, clr high for the first 4
        dut.stopped.value = 0
        for clock in range(8):
            assert dut.start.value == 0 and dut.clr.value == (clock < 4), clock
            assert dut.m_valid.value == 0
            await FallingEdge(dut.clk)
        assert dut.start.value == 1 and dut.clr.value == 0


@cocotb.test(timeout_time=10, timeout_unit="ms")
@cocotb.parametrize(tmax=[RESET_TMAX, 0, 1, 50, 255])
async def timeout(dut, tmax):
    await reset(dut, ready=0)
    dut.tmax.value = tmax
    dut.laps.value = 1234       # The count of a running ring must not get out
    dut.winner.value = 1
    for _ in range(3):
        await count(dut, dut.start, 1)
        # 800 clocks by default. A limit of 0 still gives one clock
        assert await count(dut, dut.m_valid, 1) == max(4 * tmax, 1)
        # The ring is stopped at once. It may look stopped while the result waits
        for clock in range(6):
            assert dut.start.value == 0 and result(dut) == TIMEOUT
            dut.stopped.value = clock > 2
            await FallingEdge(dut.clk)
        dut.stopped.value = 0
        dut.m_ready.value = 1
        await FallingEdge(dut.clk)
        dut.m_ready.value = 0
        assert dut.m_valid.value == 0 and result(dut) == (0, 0, 0)


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def stop_in_the_last_clock_counts(dut):
    await reset(dut)
    dut.tmax.value = 5
    for stop_at, late in ((19, 0), (20, 1)):
        await count(dut, dut.start, 1)
        for _ in range(stop_at):
            await FallingEdge(dut.clk)
        want = stop(dut, 300)
        await count(dut, dut.m_valid, 1)
        assert result(dut) == (TIMEOUT if late else want)
        await FallingEdge(dut.clk)
        dut.stopped.value = 0


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def result_waits_until_taken(dut):
    """Also while run is 0: an offered result is never withdrawn."""
    rng = random.Random(3)
    await reset(dut, ready=0)
    for _ in range(50):
        await count(dut, dut.start, 1)
        want = stop(dut, rng.randrange(1, 1 << 14), rng.getrandbits(1))
        await count(dut, dut.m_valid, 1)
        for _ in range(rng.randrange(20)):
            dut.run.value = rng.getrandbits(1)
            await FallingEdge(dut.clk)
            assert dut.m_valid.value == 1 and result(dut) == want
            assert dut.start.value == 1 and dut.clr.value == 0
        dut.run.value = 1
        dut.m_ready.value = 1
        await FallingEdge(dut.clk)
        dut.m_ready.value = 0
        dut.stopped.value = 0
        assert dut.m_valid.value == 0 and dut.start.value == 0


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def run_low_discards_the_race(dut):
    await reset(dut, run=0)
    for _ in range(100):
        await FallingEdge(dut.clk)
        assert dut.start.value == 0
    for wait in (1, 5, 30):
        dut.run.value = 1
        await count(dut, dut.start, 1)
        for _ in range(wait):
            await FallingEdge(dut.clk)
        dut.run.value = 0
        stop(dut, 300)              # Even if the ring stops in the same clock
        await FallingEdge(dut.clk)
        dut.stopped.value = 0
        for clock in range(1000):
            assert dut.start.value == 0 and dut.clr.value == (clock < 4)
            assert dut.m_valid.value == 0
            await FallingEdge(dut.clk)


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def new_trim_waits_for_the_ring(dut):
    """Taken only while start is 0, and followed by a complete CLEAR."""
    rng = random.Random(6)
    await reset(dut, ready=0)
    cocotb.start_soon(races(dut, rng))
    for _ in range(200):
        # Offer it anywhere in a race, in a waiting result or in CLEAR
        for _ in range(rng.randrange(50)):
            await FallingEdge(dut.clk)
        dut.s_valid.value = 1
        while not dut.s_ready.value:
            await FallingEdge(dut.clk)
        assert dut.start.value == 0 and dut.m_valid.value == 0
        await FallingEdge(dut.clk)
        dut.s_valid.value = 0
        for clock in range(8):
            assert dut.start.value == 0 and dut.clr.value == (clock < 4), clock
            await FallingEdge(dut.clk)
        assert dut.start.value == 1
    # Also while the racers are stopped
    dut.run.value = 0
    await count(dut, dut.start, 0)
    for _ in range(20):
        await FallingEdge(dut.clk)
    assert dut.s_ready.value == 1 and dut.clr.value == 0
    dut.s_valid.value = 1
    await FallingEdge(dut.clk)
    dut.s_valid.value = 0
    assert await count(dut, dut.clr, 0) == 4


async def races(dut, rng):
    while True:
        await one_race(dut, rng)


async def one_race(dut, rng):
    await count(dut, dut.start, 1)
    for _ in range(rng.randrange(1, 15)):
        await FallingEdge(dut.clk)
    want = stop(dut, rng.randrange(1, 1 << 14))
    await count(dut, dut.m_valid, 1)
    for _ in range(rng.randrange(15)):
        await FallingEdge(dut.clk)
    assert result(dut) == want
    dut.m_ready.value = 1
    await FallingEdge(dut.clk)
    dut.m_ready.value = 0
    dut.stopped.value = 0
