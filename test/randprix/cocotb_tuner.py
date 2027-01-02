# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""tuner against its Python reference, with ready-made results."""
import random

import cocotb
import numpy as np
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly

from model.limits import accepted
from model.mock_ring import Racer
from model.stats import Result, measure
from model.tuner import FAIL, MEASURE, PASS, Trim, Tuner


class Bench:
    """Plays the racer, stats and limits, and runs the model beside the block."""

    def __init__(self, dut, seed=1, pol=0, min_laps=0):
        self.dut, self.rng = dut, random.Random(seed)
        self.pol, self.min_laps = pol, min_laps
        self.model = Tuner(pol, min_laps)
        self.trim = Trim()

    async def start(self):
        dut = self.dut
        dut.rst_n.value = 0
        for name in ("cancel", "s_valid", "m_trim_ready", "m_meas_ready", "s_res_valid"):
            getattr(dut, name).value = 0
        dut.trim_dir.value = self.pol
        self.use(self.trim)
        cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
        for _ in range(3):
            await FallingEdge(dut.clk)
        dut.rst_n.value = 1

    def use(self, trim):
        self.trim = trim
        self.dut.trim_coarse.value = trim.coarse
        self.dut.trim_medium.value = trim.medium
        self.dut.trim_choice.value = trim.choice

    async def wait(self):
        for _ in range(self.rng.choice([0, 0, 1, 5])):
            await FallingEdge(self.dut.clk)

    async def take_trim(self, want):
        """The racer takes a code after a while. The offer may not change meanwhile."""
        dut = self.dut
        for wait in range(self.rng.randrange(4), -1, -1):
            dut.m_trim_ready.value = wait == 0
            await ReadOnly()
            assert dut.m_trim_valid.value == 1
            assert (dut.m_trim_coarse.value.to_signed(), dut.m_trim_medium.value.to_signed(),
                    int(dut.m_trim_choice.value)) == want
            await FallingEdge(dut.clk)
        dut.m_trim_ready.value = 0

    async def search(self, measure, full):
        """A whole search. measure(trim) gives a Result. Returns the verdict and the count."""
        dut, model = self.dut, self.model
        assert dut.s_ready.value == 1
        dut.s_full.value, dut.s_valid.value = full, 1
        await FallingEdge(dut.clk)
        dut.s_valid.value = 0
        model.start(self.trim, full)
        if full:
            await self.take_trim(model.trim)
            self.use(model.trim)
            await FallingEdge(dut.clk)
        count, verdict = 0, MEASURE
        while verdict == MEASURE:
            await self.wait()
            assert dut.m_meas_valid.value == 1 and dut.m_trim_valid.value == 0
            dut.m_meas_ready.value = 1
            await FallingEdge(dut.clk)
            dut.m_meas_ready.value = 0
            assert dut.m_meas_valid.value == 0 and dut.s_ready.value == 0
            await self.wait()
            result, count = measure(self.trim), count + 1
            verdict = model.decide(result)
            dut.s_res_accept.value = accepted(result, self.min_laps)
            for name in ("sum", "winner", "tmo"):
                getattr(dut, f"s_res_{name}").value = getattr(result, name)
            dut.s_res_valid.value = 1
            if verdict == MEASURE:
                await self.take_trim(model.trim)
            else:
                await ReadOnly()
                assert dut.m_valid.value == 1 and dut.m_trim_valid.value == 0
                assert dut.m_pass.value == (verdict == PASS) and dut.s_res_ready.value == 1
                await FallingEdge(dut.clk)
            dut.s_res_valid.value = 0
            self.use(model.trim)
            await FallingEdge(dut.clk)
            assert dut.m_valid.value == 0
        assert dut.s_ready.value == 1
        return verdict, count


def noise(rng):
    """Results of every kind around the limits of the rules, mostly rejected ones."""
    def draw(trim):
        races = rng.choice([256, 256, rng.randint(9, 256)])
        tmo = 9 if races < 256 else rng.choice([0, 0, 1, 8, 9, 20, 31])
        done = races - tmo
        lead = rng.choice([-done, done, 0, 1, -1, rng.randint(-done, done)])
        total = rng.choice([1000, 31_743, 31_744, 200_000, rng.randrange(1 << 20)])
        if rng.random() < 0.02:
            return Result(20_000, 300_000, lead, 0, 256)
        return Result(0, total, lead, tmo, races)
    return draw


@cocotb.test(timeout_time=100, timeout_unit="ms")
@cocotb.parametrize(pol=[0, 1])
async def every_rule(dut, pol):
    """Random results, and starting points at the ends of the trim range too."""
    bench = Bench(dut, seed=pol, pol=pol)
    await bench.start()
    verdicts = []
    for _ in range(400):
        if bench.rng.random() < 0.5:
            bench.use(Trim(bench.rng.choice([-4, 0, 4]), bench.rng.choice([-3, 0, 3]),
                           bench.rng.getrandbits(16)))
        verdicts.append((await bench.search(noise(bench.rng), full=bench.rng.random() < 0.3))[0])
    assert verdicts.count(PASS) > 30 and verdicts.count(FAIL) > 5


@cocotb.test(timeout_time=100, timeout_unit="ms")
@cocotb.parametrize(corner=["typical", "slow"], min_laps=[0, 1])
async def random_racers(dut, corner, min_laps):
    """Whole searches on mock rings: full, then quick after a drift."""
    bench = Bench(dut, seed=3, min_laps=min_laps)
    await bench.start()
    rng, counts = np.random.default_rng(4), []
    for _ in range(100):
        racer = Racer.sample(rng, corner)

        def races(trim):
            return measure(racer.race(racer.mismatch(*trim), 256, rng), stop_early=True)

        verdict, count = await bench.search(races, full=True)
        counts.append(count)
        racer.offset_ps += rng.normal(0, 1.3)
        await bench.search(races, full=False)
        assert min_laps or verdict == PASS or corner == "slow"
    assert 4 < np.mean(counts) < 20


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def beyond_the_trim_range(dut):
    bench, rng, racer = Bench(dut), np.random.default_rng(5), Racer(offset_ps=250.0)
    await bench.start()
    seen = set()

    def races(trim):
        seen.add(trim.choice)
        return measure(racer.race(racer.mismatch(*trim), 256, rng), stop_early=True)

    verdict, count = await bench.search(races, full=True)
    assert verdict == FAIL and 64 <= count <= 80 and len(seen) == 64
    # The next search has other patterns
    before, seen = seen, set()
    await bench.search(races, full=False)
    assert len(seen - before) >= 63


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def cancel(dut):
    """In every state, and without an offer in that clock."""
    bench = Bench(dut)
    await bench.start()
    for stage in range(4):
        dut.s_full.value = dut.s_valid.value = 1
        await FallingEdge(dut.clk)
        dut.s_valid.value = 0
        if stage >= 1:
            dut.m_trim_ready.value = 1
            await FallingEdge(dut.clk)
            dut.m_trim_ready.value = 0
            bench.model.start(bench.trim, full=True)
        if stage >= 2:
            dut.m_meas_ready.value = 1
            await FallingEdge(dut.clk)
            dut.m_meas_ready.value = 0
        dut.s_res_valid.value = stage == 3
        dut.s_res_accept.value = 0
        dut.cancel.value = 1
        await ReadOnly()
        assert not (dut.m_trim_valid.value or dut.m_meas_valid.value or dut.m_valid.value)
        await FallingEdge(dut.clk)
        dut.cancel.value = dut.s_res_valid.value = 0
        assert dut.s_ready.value == 1
    # Nothing of it is left
    assert (await bench.search(noise(random.Random(1)), full=True))[0] in (PASS, FAIL)
