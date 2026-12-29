# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""stats against its Python reference, with ready-made race results."""
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly

from model.stats import ACC_TOP, SUM_TOP, TMO_TOP, Result, Stats

T = (0, 0, 1)


class Bench:
    def __init__(self, dut, seed=1):
        self.dut, self.rng, self.model = dut, random.Random(seed), Stats()

    async def start(self):
        dut = self.dut
        dut.rst_n.value = 0
        for name in ("cancel", "s_valid", "s_race_valid"):
            getattr(dut, name).value = 0
        dut.m_ready.value = 1
        cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
        for _ in range(3):
            await FallingEdge(dut.clk)
        dut.rst_n.value = 1

    async def request(self, racer=0, skip=0, stop_early=False):
        dut = self.dut
        assert dut.s_ready.value == 1
        dut.s_racer.value, dut.s_skip.value, dut.s_stop_early.value = racer, skip, stop_early
        dut.s_valid.value = 1
        await FallingEdge(dut.clk)
        # Another request waits and changes nothing
        dut.s_racer.value, dut.s_skip.value, dut.s_stop_early.value = 3 - racer, 7, not stop_early
        assert dut.s_ready.value == 0 and dut.busy_reg.value == 1 and dut.m_racer.value == racer
        await FallingEdge(dut.clk)
        dut.s_valid.value = 0
        self.racer = racer
        self.model.start(skip, stop_early)

    async def race(self, laps, winner, timeout, gap=0):
        """Hands over one race. Returns the result of the model, if it was the last."""
        dut = self.dut
        for _ in range(gap):
            await FallingEdge(dut.clk)
        # After a timeout the laps and the winner must not matter
        dut.s_race_laps.value = self.rng.getrandbits(14) if timeout else laps
        dut.s_race_winner.value = self.rng.getrandbits(1) if timeout else winner
        dut.s_race_timeout.value = timeout
        dut.s_race_valid.value = 1
        clocks = 0
        while not dut.s_race_ready.value:
            await FallingEdge(dut.clk)
            clocks += 1
            assert clocks <= 255
        assert dut.busy_reg.value == 1
        await FallingEdge(dut.clk)
        dut.s_race_valid.value = 0
        return self.model.race(laps, winner, timeout)

    async def finish(self, result):
        """The result is offered once, and taken."""
        dut, offers = self.dut, 0
        for _ in range(258):
            if not dut.busy_reg.value:
                break
            if dut.m_valid.value:
                offers += 1
                assert (min(int(dut.m_acc.value), ACC_TOP), min(int(dut.m_sum.value), SUM_TOP),
                        dut.m_winner.value, dut.m_tmo.value, dut.m_racer.value) == (
                    result.acc, result.sum, result.winner, result.tmo, self.racer)
            await FallingEdge(dut.clk)
        assert dut.busy_reg.value == 0 and dut.m_valid.value == 0 and offers == 1

    async def measure(self, races, gap=lambda: 0, **request):
        await self.request(**request)
        for i, race in enumerate(races, 1):
            if (result := await self.race(*race, gap=gap())) is not None:
                await self.finish(result)
                return result, i
        raise AssertionError("not enough races")


def draw(rng, n):
    """Races of a random kind: from equal ones to the whole range."""
    top, spread = 1 << rng.randrange(1, 15), rng.choice([0, 3, 8, 30, 300, 1 << 14])
    late, wins, middle = rng.choice([0, 0, 0.02, 0.04, 0.5, 1]), rng.random(), rng.randrange(top)
    return [T if rng.random() < late else
            (min(max(middle + rng.randint(-spread, spread), 0), 16383), int(rng.random() < wins), 0)
            for _ in range(n)]


@cocotb.test(timeout_time=200, timeout_unit="ms")
@cocotb.parametrize(seed=[1, 2])
async def same_as_the_model(dut, seed):
    bench = Bench(dut, seed)
    rng = bench.rng
    await bench.start()
    early = 0
    for _ in range(60):
        most = rng.choice([0, 0, 5, 40])
        result, _ = await bench.measure(draw(rng, 264), gap=lambda: rng.randint(0, most),
                                        racer=rng.randrange(4), skip=rng.choice([0, 1, 4, 7]),
                                        stop_early=rng.random() < 0.5)
        early += result.races < 256
    assert 5 < early < 55


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def largest_values(dut):
    bench = Bench(dut)
    await bench.start()
    for races, want in (
            ([(0 if i % 2 else 16383, 1, 0) for i in range(256)],
             (ACC_TOP, SUM_TOP, 256, 0)),
            ([(16383, 1, 0)] * 256, (0, SUM_TOP, 256, 0)),
            ([(16383, 0, 0)] * 256, (0, SUM_TOP, -256, 0)),
            ([(4200, 0, 0)] * 256, (0, SUM_TOP, -256, 0)),      # Would wrap round to 26,624
            ([T] * 256, (0, 0, 0, TMO_TOP)),
            ([T] * 30 + [(700, 0, 0)] * 226, (0, 226 * 700, -226, 30)),
            # One step under the top, on it, and as far past it as possible
            ([(3071, 0, 0)] * 255 + [(3326, 0, 0)], (ACC_TOP, 255 * 3071 + 3326, -256, 0)),
            ([(3072, 0, 0)] * 256, (0, SUM_TOP, -256, 0)),
            ([(3071, 0, 0)] * 256, (0, 256 * 3071, -256, 0)),
            ([(700, 0, 0)] * 255 + [(828, 0, 0)], (128 ** 2, 255 * 700 + 828, -256, 0)),
            ([(700, 0, 0)] * 255 + [(827, 0, 0)], (127 ** 2, 255 * 700 + 827, -256, 0)),
            ([(700, 0, 0)] * 254 + [(827, 0, 0), (572, 0, 0)],
             (ACC_TOP, 254 * 700 + 827 + 572, -256, 0)),
            # Ties and the smallest majorities, in both orders
            *(([(700, a, 0)] * n + [(700, 1 - a, 0)] * (256 - n),
               (0, 256 * 700, (2 * n - 256) * (1 if a else -1), 0))
              for a in (0, 1) for n in (127, 128, 129, 255))):
        result, used = await bench.measure(races)
        assert used == 256 and result == Result(*want, 256)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def early_stop_only_when_asked(dut):
    bench = Bench(dut)
    await bench.start()
    races = [(700, 1, 0), T] * 128
    assert (await bench.measure(races, stop_early=True))[1] == 18
    assert (await bench.measure(races))[1] == 256
    assert (await bench.measure([T] * 8 + [(700, 1, 0)] * 248, stop_early=True))[1] == 256



@cocotb.test(timeout_time=20, timeout_unit="ms")
async def cancel(dut):
    bench = Bench(dut, 4)
    await bench.start()
    await bench.measure(draw(bench.rng, 256), racer=2)
    for races in (0, 1, 50, 256):
        await bench.request(racer=1)
        dut.m_ready.value = 0       # So that 256 races do not finish it first
        for i in range(races):
            await bench.race(300 * (i % 2), 1, 0)
        dut.cancel.value = dut.m_ready.value = 1
        await FallingEdge(dut.clk)
        dut.cancel.value = 0
        for _ in range(300):
            assert dut.busy_reg.value == 0 and dut.m_valid.value == 0
            await FallingEdge(dut.clk)
        await bench.measure(draw(bench.rng, 256), racer=3)      # Nothing is left of it


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def result_waits_until_it_is_taken(dut):
    """Races are taken and ignored meanwhile."""
    bench = Bench(dut, 5)
    await bench.start()
    await bench.measure(draw(bench.rng, 256), racer=2)
    await bench.request(racer=1)
    for race in [(300 * (i % 2), 1, 0) for i in range(256)]:
        result = await bench.race(*race)
    dut.m_ready.value = 0
    dut.s_race_laps.value, dut.s_race_timeout.value, dut.s_race_valid.value = 9000, 0, 1
    for i in range(600):
        await ReadOnly()
        assert dut.busy_reg.value == 1 and dut.s_race_ready.value == 1
        await FallingEdge(dut.clk)
        if i >= 260:
            assert dut.m_valid.value == 1
    dut.m_ready.value = 1
    await bench.finish(result)



@cocotb.test(timeout_time=1, timeout_unit="ms")
async def idle_takes_every_race(dut):
    bench = Bench(dut)
    await bench.start()
    dut.s_race_laps.value, dut.s_race_winner.value, dut.s_race_timeout.value = 700, 1, 0
    dut.s_race_valid.value = 1
    for _ in range(600):
        assert dut.s_race_ready.value == 1 and dut.busy_reg.value == 0
        await FallingEdge(dut.clk)
