# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""trng_core with simulated racers: what the host reads against what the rings did."""
import json
import random
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge
from cocotb.utils import get_sim_time

from model.lap_timer import lap_ps
from model.mock_ring import Racer
from racer_mock import load
from trng_regs import Reg

IDLE, RUN, RAW, LAP = 0, 1, 2, 3
BALANCE_SEEDS = 1, 2, 3, 4


class Bench:
    load = staticmethod(load)

    def __init__(self, dut):
        self.dut = dut
        self.n = len(dut.mon)
        self.channels = [dut.g_racer[i].racer_ch_inst for i in range(self.n)]
        self.log = [[] for _ in range(self.n)]      # Every result a channel offers
        self.restarts = 0

    async def start(self, *racers):
        dut = self.dut
        dut.rst_n.value = 0
        for name in ("inhibit", "active", "s_wr_axis_tvalid", "m_rd_axis_tready"):
            getattr(dut, name).value = 0
        cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
        for i, channel in enumerate(self.channels):
            self.load(channel.racer_inst, racers[i % len(racers)], seed=i + 5)
            cocotb.start_soon(self._watch_results(i, channel))
        cocotb.start_soon(self._watch_restart())
        await ClockCycles(dut.clk, 3)
        await FallingEdge(dut.clk)
        self.restarts = 0       # Not what happened before the reset
        for channel in self.channels:
            cocotb.start_soon(self._watch_trim(channel))
        dut.rst_n.value = 1

    async def _watch_results(self, i, channel):
        while True:
            await RisingEdge(channel.m_valid)
            await FallingEdge(self.dut.clk)
            if not self.dut.restart.value:      # Else it is dropped on purpose
                self.log[i].append((int(channel.m_timeout.value), int(channel.m_winner.value),
                                    int(channel.m_laps.value), channel.trim_coarse.value.to_signed()))

    async def _watch_trim(self, channel):
        """The select bits change only while start is 0."""
        while True:
            await channel.sel.value_change
            await ReadOnly()
            assert channel.start.value == 0 and channel.clr.value == 1

    async def _watch_restart(self):
        while True:
            await RisingEdge(self.dut.restart)
            self.restarts += 1

    async def write(self, address, *data):
        """Returns the longest wait for one byte, in ns."""
        dut, longest = self.dut, 0
        dut.active.value = 1
        await FallingEdge(dut.clk)
        for byte in (address, *data):
            dut.s_wr_axis_tdata.value = byte
            dut.s_wr_axis_tvalid.value = 1
            begin = get_sim_time("ns")
            while not dut.s_wr_axis_tready.value:
                await FallingEdge(dut.clk)
            longest = max(longest, get_sim_time("ns") - begin)
            await FallingEdge(dut.clk)
            dut.s_wr_axis_tvalid.value = 0
        dut.active.value = 0
        await FallingEdge(dut.clk)
        return longest

    async def ctrl(self, value, racer=0):
        """Changes the mode. What was logged before does not count any more."""
        await self.write(Reg.CTRL, value | racer << 2)
        for log in self.log:
            log.clear()

    async def read(self):
        dut = self.dut
        value = int(dut.m_rd_axis_tdata.value)
        dut.m_rd_axis_tready.value = 1
        await FallingEdge(dut.clk)
        dut.m_rd_axis_tready.value = 0
        return value

    async def data(self, n, rng=None):
        """The next n valid bytes, read after random waits."""
        await self.write(Reg.DATA)
        result = []
        for _ in range(n):
            while not self.dut.ready.value:
                await FallingEdge(self.dut.clk)
            if rng:
                await ClockCycles(self.dut.clk, rng.choice([1, 9, 300, 1200]))
                await FallingEdge(self.dut.clk)
            result.append(await self.read())
        return result

    async def peek(self, address, n=1):
        """Reads registers in one transfer, which stays open."""
        await self.write(address)
        self.dut.active.value = 1
        return [await self.read() for _ in range(n)]

    def running(self):
        return [int(c.racer_inst.running.value) for c in self.channels]


def word(result):
    timeout, winner, laps, _ = result
    return timeout << 15 | winner << 14 | laps


def words(data):
    return [data[i] << 8 | data[i + 1] for i in range(0, len(data), 2)]


# Short races, some of them later than the timeout of 4 us
VARIED = Racer(offset_ps=0.0, noise_ps=60.0)


@cocotb.test(timeout_time=8, timeout_unit="ms")
@cocotb.parametrize(racer=[0, 1, 2])
async def lap_records(dut, racer):
    """One record per race, without a gap, however slowly they are read."""
    bench, rng = Bench(dut), random.Random(racer)
    await bench.start(VARIED)
    if racer >= bench.n:
        return
    await bench.write(Reg.TMAX, 50)
    await bench.ctrl(LAP, racer)
    seen = words(await bench.data(400, rng))
    log = bench.log[racer]
    assert seen == [word(r) for r in log[:200]] and len(log) <= 210     # 8 more in the buffer
    assert bench.restarts == 1
    assert {r[0] for r in log} == {0, 1} == {r[1] for r in log}     # Both happened


@cocotb.test(timeout_time=8, timeout_unit="ms")
@cocotb.parametrize(racer=[0, 1, 2])
async def raw_bits(dut, racer):
    """laps[1] of every race that did not time out, oldest bit on top."""
    bench, rng = Bench(dut), random.Random(racer)
    await bench.start(VARIED)
    if racer >= bench.n:
        return
    await bench.write(Reg.TMAX, 50)
    pins = []

    async def pin():
        while True:
            await FallingEdge(dut.clk)
            if dut.raw_valid.value:
                pins.append(int(dut.raw_bit.value))

    cocotb.start_soon(pin())
    await bench.ctrl(RAW, racer)
    seen = [int(b) for byte in await bench.data(50, rng) for b in f"{byte:08b}"]
    bits = [laps >> 1 & 1 for timeout, _, laps, _ in bench.log[racer] if not timeout]
    assert seen == bits[:400] == pins[:400] and len(bits) <= 537
    assert any(r[0] for r in bench.log[racer]) and bench.restarts == 1


@cocotb.test(timeout_time=8, timeout_unit="ms")
async def trim_change(dut):
    """A new trim is taken soon although nobody reads, and the next record is its own."""
    bench, rng = Bench(dut), random.Random(3)
    racer = bench.n - 1
    await bench.start(Racer(offset_ps=0.0, noise_ps=1.0))
    await bench.ctrl(LAP, racer)
    await bench.write(Reg.MANUAL, 1)
    for i in range(60):
        coarse = 4 - i % 2 if i % 4 < 2 else -4 + i % 2
        await bench.write(Reg.TRIM_STEP, coarse & 15)
        # The next byte is taken before a byte at 400 kHz would end
        assert await bench.write(Reg.CTRL, LAP | racer << 2) < 20_000
        assert dut.trim_coarse.value.to_unsigned() >> 4 * racer & 15 == coarse & 15
        seen = words(await bench.data(2 * rng.randrange(1, 4)))
        log = [word(r) for r in bench.log[racer] if r[3] == coarse]
        assert seen == log[:len(seen)]
        assert all(10 < (w & 0x3FFF) < 40 and w >> 14 == (coarse > 0) for w in seen)
        bench.log[racer].clear()
        # Half a record read, one waiting, or in the middle of a race
        await bench.data(rng.randrange(3))
        await ClockCycles(dut.clk, rng.choice([1, 17, 40, 2000]))
        await FallingEdge(dut.clk)


@cocotb.test(timeout_time=8, timeout_unit="ms")
async def changes_of_source(dut):
    """After every change the first bit is the first of the new source."""
    bench, rng = Bench(dut), random.Random(4)
    await bench.start(Racer(offset_ps=-30.0, noise_ps=3.0), Racer(offset_ps=60.0, noise_ps=3.0))
    before = None
    for _ in range(150):
        mode, racer = rng.choice([IDLE, RUN, RAW, LAP, LAP]), rng.randrange(bench.n)
        await bench.ctrl(mode, racer)
        sampled = mode in (RAW, LAP)
        if (mode, racer if sampled else 0) != before:
            assert dut.ready.value == 0
        before = mode, racer if sampled else 0
        if not sampled:
            await FallingEdge(dut.clk)
            assert dut.raw_bit.value == 0       # The last bit does not stay on the pin
        if mode == LAP:
            # A repeated setting changes nothing, so start again from IDLE
            await bench.ctrl(IDLE)
            await bench.ctrl(LAP, racer)
            seen = words(await bench.data(2 * rng.randrange(1, 4)))
            assert seen == [word(r) for r in bench.log[racer][:len(seen)]]
            assert all(w >> 14 == racer % 2 for w in seen)
        await bench.data(rng.randrange(3) if sampled else 0)
        await ClockCycles(dut.clk, rng.choice([1, 30, 500]))
        await FallingEdge(dut.clk)


@cocotb.test(timeout_time=8, timeout_unit="ms")
async def which_rings_run(dut):
    """Mode, ENABLE and inhibit, and the debug pins stay 0 outside RAW and LAP."""
    bench = Bench(dut)
    await bench.start(Racer(offset_ps=2.0))
    ones = {"mon": 0, "raw_bit": 0, "raw_valid": 0}
    everything = (1 << bench.n) - 1

    async def watch(clocks):
        ran = [0] * bench.n
        ones.update(dict.fromkeys(ones, 0))
        for _ in range(clocks):
            await FallingEdge(dut.clk)
            ran = [a | b for a, b in zip(ran, bench.running())]
            for name in ones:
                ones[name] |= int(getattr(dut, name).value)
        return sum(bit << i for i, bit in enumerate(ran))

    assert await watch(500) == 0
    for enable in range(everything + 1):
        await bench.write(Reg.ENABLE, enable)
        for mode in (RUN, RAW, LAP):
            await bench.ctrl(mode)
            await bench.data(0)
            dut.m_rd_axis_tready.value = 1      # Reads all the time
            assert await watch(1500) == enable
            debug = mode != RUN and enable
            assert ones["mon"] == (enable if debug else 0)
            assert ones["raw_valid"] == (debug and enable & 1)
            dut.inhibit.value = 1
            await ClockCycles(dut.clk, 2)
            assert await watch(500) == 0
            dut.inhibit.value = 0
            dut.m_rd_axis_tready.value = 0
        await bench.ctrl(IDLE)
        await ClockCycles(dut.clk, 2)
        assert await watch(500) == 0 and not any(ones.values())
    assert dut.alarm.value == 1 and dut.irq_low.value == 0


@cocotb.test(timeout_time=8, timeout_unit="ms")
async def inhibit_keeps_the_records(dut):
    bench, rng = Bench(dut), random.Random(5)
    await bench.start(Racer(offset_ps=-8.0, noise_ps=2.0))
    await bench.ctrl(LAP)

    async def pin():
        while True:
            await ClockCycles(dut.clk, rng.randrange(1, 300))
            dut.inhibit.value = 1 - int(dut.inhibit.value)

    cocotb.start_soon(pin())
    seen = words(await bench.data(80, rng))
    assert seen == [word(r) for r in bench.log[0][:40]]
    assert not any(w >> 14 for w in seen)       # No timeout, and nothing cut short


@cocotb.test(timeout_time=8, timeout_unit="ms")
async def lap_time(dut):
    """LAPTIME of every racer, in RUN with a closed gate. 0 after a change of SEL, and with
    races that are too short."""
    bench, laps = Bench(dut), (4070.0, 2710.0, 6520.0, 3300.0)
    await bench.start(*(Racer(offset_ps=1.5 * lap / 4070, noise_ps=0.5, lap_ps=lap) for lap in laps))
    for racer in range(bench.n):
        await bench.ctrl(RUN, racer)
        assert await bench.peek(Reg.LAPTIME) == [0]
        await ClockCycles(dut.clk, 1700)
        await FallingEdge(dut.clk)
        clocks = (await bench.peek(Reg.LAPTIME))[0]
        assert abs(lap_ps(clocks) - laps[racer]) < 40, (racer, clocks)
    bench.channels[0].racer_inst.offset_ps.value = 20.0
    await ClockCycles(dut.clk, 1700)        # No old race is left
    await bench.ctrl(RUN, 3)
    await bench.ctrl(RUN, 0)
    await ClockCycles(dut.clk, 3000)
    assert await bench.peek(Reg.LAPTIME) == [0]


@cocotb.test(timeout_time=30, timeout_unit="ms")
@cocotb.parametrize(seed=BALANCE_SEEDS)
async def balance(dut, seed):
    """Counts the ones in 25,000 raw bits, and in laps[0] of the same races.
    test_blocks.py adds up the four runs and checks the limits."""
    bench, bits, ones, low = Bench(dut), 0, 0, 0
    # A short way to the end, but the usual spread of 5 laps
    await bench.start(Racer(offset_ps=-3.4, noise_ps=2.7, close_ps=1900.0, miss_laps=0.03))
    channel = bench.channels[0]
    channel.racer_inst.seed.value = 1000 + seed
    await bench.write(Reg.ENABLE, 1)
    await bench.ctrl(RAW)
    await bench.data(0)
    dut.m_rd_axis_tready.value = 1              # Never lets a byte wait
    while bits < 25_000:
        await RisingEdge(channel.m_valid)
        await FallingEdge(dut.clk)
        low += int(channel.m_laps.value) & 1
        await RisingEdge(dut.raw_valid)
        ones += int(dut.raw_bit.value)
        bits += 1
    Path("balance.json").write_text(json.dumps([bits, ones, low]))
