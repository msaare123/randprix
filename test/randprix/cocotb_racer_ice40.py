# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""A whole channel with the real netlist of the iCE40 racer, and a 4 MHz clock.

The cells have typical delays but no noise, so every race at one trim is the same."""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge


async def race(dut, coarse=0, medium=0, choice=0):
    """(laps, winner, timeout) of one race, with the laps counted by the test as well."""
    dut.s_coarse.value, dut.s_medium.value, dut.s_choice.value = coarse, medium, choice
    dut.s_valid.value = 1
    await RisingEdge(dut.clk)
    while not dut.s_ready.value:
        await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.s_valid.value = 0
    edges = 0

    async def count():
        nonlocal edges
        await RisingEdge(dut.start)
        while True:
            await RisingEdge(dut.racer_inst.ak)
            edges += 1

    counter = cocotb.start_soon(count())
    await RisingEdge(dut.m_valid)
    counter.cancel()
    result = int(dut.m_laps.value), int(dut.m_winner.value), int(dut.m_timeout.value)
    dut._log.info(f"coarse {coarse}, medium {medium}, choice {choice:04x}: {result}")
    assert result[2] or result[0] == edges
    return result


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def trim_steers_the_race(dut):
    """The sign of every kind of step decides the winner, and its size the laps."""
    dut.rst_n.value, dut.run.value, dut.tmax.value = 0, 1, 255
    dut.s_valid.value, dut.m_ready.value = 0, 1
    cocotb.start_soon(Clock(dut.clk, 250, "ns").start())
    for _ in range(3):
        await FallingEdge(dut.clk)
    dut.rst_n.value = 1

    assert await race(dut) == (0, 0, 1), "equal halves: the race must not end"
    for name, one_step in {"coarse": 50, "medium": 280}.items():
        for steps in 1, 3:
            for sign in 1, -1:
                laps, winner, late = await race(dut, **{name: sign * steps})
                assert not late and winner == (sign > 0), "a positive code widens the gap"
                assert 0.8 < laps * steps / one_step < 1.2
    # Choice bits have no fixed direction, but each must do something, and the halves differ
    for bit in range(8):
        a, b = await race(dut, choice=1 << bit), await race(dut, choice=0x100 << bit)
        assert not a[2] and not b[2] and a[1] != b[1]
