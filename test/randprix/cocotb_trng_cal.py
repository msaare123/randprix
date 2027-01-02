# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""trng_core with calibrations: CAL, AUTO_CAL, inhibit and LOCK.

The rings are quick ones. Their lap counts follow the trim in use as the mock ring
says, and the models follow gates, stats and tuner, see Shadow.
"""
import cocotb
import numpy as np
from cocotb.triggers import ClockCycles, FallingEdge, Timer

from cocotb_trng_core import IDLE, LAP, RAW, RUN
from cocotb_trng_gates import Quick, Shadow
from model.mock_ring import Racer
from model.tuner import FAIL as GIVE_UP
from model.tuner import PASS
from trng_regs import Reg

AUTO, FULL = 0x10, 0x10


class Trimmed(Quick):
    """Rings with a mismatch, which the trim changes."""

    def load(self, ring, racer, seed):
        ring.seed.value, ring.max_laps.value = seed, racer.max_laps

    async def start(self, *racers):
        self.racers = [racers[i % len(racers)] for i in range(self.n)]
        self.swapped = False                # Trim steps work the other way round
        self.stuck = [False] * self.n       # Repeats itself in the health tests
        for i in range(self.n):
            self.update(i, (0, 0, 0))       # What the reset gives, not what was there before
            cocotb.start_soon(self._follow(i))
        await super().start(*self.racers)

    def update(self, i, trim=None):
        racer, channel = self.racers[i], self.channels[i]
        sel = [getattr(channel, f"trim_{x}").value for x in ("coarse", "medium", "choice")]
        trim = trim or (sel[0].to_signed(), sel[1].to_signed(), int(sel[2]))
        mismatch = racer.mismatch(*trim)
        if self.swapped:
            mismatch = racer.mismatch(-trim[0], -trim[1], trim[2])
        laps, sigma = racer.expected(max(abs(mismatch), 0.05))
        ring = channel.racer_inst
        ring.mean_laps.value, ring.win.value = round(laps), mismatch > 0
        ring.sigma_laps.value = 0 if self.stuck[i] else max(1, round(sigma))

    async def _follow(self, i):
        while True:
            await self.channels[i].sel.value_change
            await Timer(1, "ns")
            self.update(i)

    async def get_stuck(self, i, value=True):
        self.stuck[i] = value
        self.update(i)

    async def write(self, address, *data):
        await FallingEdge(self.dut.clk)     # The test may have waited for a rising edge
        return await super().write(address, *data)

    async def finished(self):
        while not self.dut.cal_pending.value:
            await FallingEdge(self.dut.clk)
        while self.dut.cal_pending.value:
            await ClockCycles(self.dut.clk, 20)
            await FallingEdge(self.dut.clk)


def factory(seed, n=2):
    rng = np.random.default_rng(seed)
    return [Racer.sample(rng) for _ in range(n)]


async def stay_stopped(bench):
    await ClockCycles(bench.dut.clk, 1000)
    for _ in range(100):
        await FallingEdge(bench.dut.clk)
        assert not any(bench.running())


@cocotb.test(timeout_time=12, timeout_unit="ms")
async def cal_in_idle(dut):
    """All enabled racers run, only the requested ones change, and all stop afterwards."""
    bench = Trimmed(dut)
    await bench.start(*factory(1))
    shadow, everything = Shadow(bench), (1 << bench.n) - 1
    assert await bench.peek(Reg.CAL) == [0]
    # A racer that is switched off waits, and no ring runs for it
    await bench.write(Reg.ENABLE, 0)
    await bench.write(Reg.CAL, FULL | 1)
    await stay_stopped(bench)
    assert int(dut.cal_pending.value) == 1
    await bench.write(Reg.ENABLE, everything)
    ran = set()
    await bench.write(Reg.CAL)
    while dut.cal_pending.value:
        ran |= {i for i, r in enumerate(bench.running()) if r}
        assert int(dut.cal_pending.value) == 1
        await ClockCycles(dut.clk, 7)
        await FallingEdge(dut.clk)
    assert ran == set(range(bench.n))
    assert [s[:2] + s[3:] for s in shadow.searches] == [(0, 1, PASS)]
    assert dut.usable.value == 1 and await bench.peek(Reg.CAL) == [0]
    assert (await bench.peek(Reg.IRQ))[0] == 0x08 and await bench.peek(Reg.FAIL) == [0]
    if bench.n > 1:
        assert shadow.trim(1) == (0, 0, 0)
    await stay_stopped(bench)
    await bench.write(Reg.CAL, FULL | everything)
    await bench.finished()
    assert dut.usable.value == everything and dut.alarm.value == 0
    # A quick one starts from the present trim, and this one is still good
    trims = [shadow.trim(i) for i in range(bench.n)]
    shadow.searches.clear()
    await bench.write(Reg.CAL, everything)
    await bench.finished()
    assert [s[:3] for s in shadow.searches] == [(i, 0, 1) for i in range(bench.n)]
    assert trims == [shadow.trim(i) for i in range(bench.n)]
    await stay_stopped(bench)


@cocotb.test(timeout_time=12, timeout_unit="ms")
async def cal_in_run(dut):
    """The other racers keep the output going. Random byte values go on after it."""
    bench = Trimmed(dut)
    await bench.start(*factory(2))
    shadow, everything = Shadow(bench), (1 << bench.n) - 1
    await bench.write(Reg.CTRL, RUN)
    await bench.write(Reg.CAL, FULL | everything)
    await bench.finished()
    last = bench.n - 1
    bench.racers[last].offset_ps += 6
    bench.update(last)
    await shadow.until(lambda: shadow.gates[last].spread_fail)
    assert (await bench.peek(Reg.IRQ))[0] & 1
    # Without AUTO_CAL nothing happens until CAL is written
    await ClockCycles(dut.clk, 20_000)
    await FallingEdge(dut.clk)
    assert dut.cal_pending.value == 0 and shadow.trim(last) == shadow.tuner.trim
    before = len(shadow.mixed)
    await bench.write(Reg.CAL, 1 << last)
    await bench.finished()
    if bench.n > 1:
        assert len(shadow.mixed) - before > 256 and dut.alarm.value == 0
    assert dut.usable.value == everything and await bench.peek(Reg.SPREAD) == [0]
    before = len(shadow.mixed)
    await shadow.until(lambda: len(shadow.mixed) > before + 100)


@cocotb.test(timeout_time=12, timeout_unit="ms")
@cocotb.parametrize(mode=[RAW, LAP])
async def cal_while_reading(dut, mode):
    """The selected racer is tuned as fast as the host reads, the other one at full speed."""
    bench = Trimmed(dut)
    await bench.start(*factory(1))
    shadow = Shadow(bench)
    await bench.write(Reg.CTRL, mode)
    await bench.write(Reg.CAL, FULL | 1)
    await ClockCycles(dut.clk, 30_000)
    assert not shadow.searches and int(dut.cal_pending.value) == 1
    await bench.write(Reg.DATA)
    while dut.cal_pending.value:
        if dut.ready.value:
            await bench.read()
        await FallingEdge(dut.clk)
    assert shadow.searches[0][3] == PASS and dut.usable.value == 1
    if bench.n > 1:
        restarts = bench.restarts
        await bench.write(Reg.CAL, FULL | 2)
        await bench.finished()              # Nobody reads
        assert dut.usable.value == 3 and bench.restarts == restarts


@cocotb.test(timeout_time=60, timeout_unit="ms")
async def beyond_the_trim_range(dut):
    """The racer is marked failed, and a CAL with a full search repairs it later."""
    bench = Trimmed(dut)
    good, far = factory(1)
    offset, far.offset_ps = far.offset_ps, 250.0
    await bench.start(*[good] * (bench.n - 1), far)
    shadow, last = Shadow(bench), bench.n - 1
    await bench.write(Reg.CTRL, RUN)
    await bench.write(Reg.CAL, FULL | 0x0F)
    await bench.finished()
    assert shadow.searches[-1][3] == GIVE_UP
    assert await bench.peek(Reg.FAIL) == [0x10 << last] and dut.alarm.value == (bench.n == 1)
    assert (await bench.peek(Reg.IRQ))[0] & 9 == 9 and dut.irq_low.value == 1
    # It fails again: another event
    await bench.write(Reg.IRQ, 0x0F)
    assert await bench.peek(Reg.IRQ) == [0]
    await bench.write(Reg.CAL, 1 << last)
    await bench.finished()
    assert (await bench.peek(Reg.IRQ))[0] & 9 == 9
    far.offset_ps = offset
    bench.update(last)
    await bench.write(Reg.CAL, FULL | 1 << last)
    await bench.finished()
    assert await bench.peek(Reg.FAIL) == [0] and int(dut.usable.value) >> last == 1


@cocotb.test(timeout_time=24, timeout_unit="ms")
async def auto_cal(dut):
    """A failed racer recovers without the driver, but only three times."""
    bench = Trimmed(dut)
    await bench.start(*factory(2))
    shadow, last, everything = Shadow(bench), bench.n - 1, (1 << bench.n) - 1
    await bench.write(Reg.CTRL, RUN | AUTO)
    await bench.write(Reg.CAL, FULL | everything)
    await bench.finished()
    await bench.write(Reg.IRQ, 0x0F)
    shadow.searches.clear()
    bench.racers[last].offset_ps += 6
    bench.update(last)
    await bench.finished()
    assert shadow.searches[0][:2] == (last, 0) and shadow.searches[-1][3] == PASS
    assert dut.usable.value == everything and await bench.peek(Reg.FAIL, 1) == [0]
    assert (await bench.peek(Reg.IRQ))[0] & 9 == 9      # The driver still learns about it
    # Stuck in every health test: two attempts are left
    shadow.searches.clear()
    await bench.get_stuck(last)
    while len(shadow.searches) < 2:
        # Searches need the spread, and only the health test after it is stuck
        testing = shadow.gates[last].state != "CLOSED"
        if bench.stuck[last] != testing:
            await bench.get_stuck(last, testing)
        await FallingEdge(dut.clk)
    await bench.get_stuck(last)
    await shadow.until(lambda: not dut.cal_pending.value)
    await ClockCycles(dut.clk, 20_000)
    await FallingEdge(dut.clk)
    assert [s[:2] for s in shadow.searches] == [(last, 1)] * 2 and dut.cal_pending.value == 0
    assert await bench.peek(Reg.FAIL) == [1 << last]
    await bench.write(Reg.IRQ, 0x0F)                    # Gives no new attempt
    await ClockCycles(dut.clk, 1000)
    assert dut.cal_pending.value == 0
    await bench.get_stuck(last, False)
    await bench.write(Reg.CAL, 1 << last)
    await bench.finished()
    assert dut.usable.value == everything


@cocotb.test(timeout_time=24, timeout_unit="ms")
async def inhibit_and_auto_cal(dut):
    """After the pause no bit leaves before a quick calibration has passed."""
    bench = Trimmed(dut)
    await bench.start(*factory(2))
    shadow, everything = Shadow(bench), (1 << bench.n) - 1
    await bench.write(Reg.CTRL, RUN)
    await bench.write(Reg.CAL, FULL | everything)
    await bench.finished()
    for auto in (0, 1):
        await bench.write(Reg.CTRL, RUN | auto << 4)
        await bench.write(Reg.IRQ, 0x0F)
        shadow.searches.clear()
        dut.inhibit.value = 1
        await ClockCycles(dut.clk, 3)
        await FallingEdge(dut.clk)
        assert dut.usable.value == (0 if auto else everything)
        await ClockCycles(dut.clk, 20_000)
        await FallingEdge(dut.clk)
        assert not any(bench.running())
        before = len(shadow.mixed)
        dut.inhibit.value = 0
        if not auto:
            await shadow.until(lambda: len(shadow.mixed) > before + 100)
            assert not shadow.searches
            continue
        while not dut.usable.value:
            await FallingEdge(dut.clk)
        assert len(shadow.mixed) == before
        await shadow.until(lambda: not dut.cal_pending.value)      # Ends as the last gate opens
        assert [s[:2] for s in shadow.searches] == [(i, 0) for i in range(bench.n)]
        assert dut.usable.value == everything and await bench.peek(Reg.FAIL) == [0]
        assert await bench.peek(Reg.IRQ) == [0x08]
        assert not int(dut.cal_ctrl_inst.attempts_reg.value)
    # A calibration that is interrupted starts again, as the full one it was
    shadow.searches.clear()
    await bench.write(Reg.CAL, FULL | 1)
    await ClockCycles(dut.clk, 3000)
    await FallingEdge(dut.clk)
    dut.inhibit.value = 1
    await ClockCycles(dut.clk, 3000)
    await FallingEdge(dut.clk)
    dut.inhibit.value = 0
    await bench.finished()
    assert shadow.searches[0][:2] == (0, 1) and dut.usable.value == everything


@cocotb.test(timeout_time=12, timeout_unit="ms")
async def lock(dut):
    """Ends manual mode, calibrates by itself, and ignores every blocked write."""
    bench = Trimmed(dut)
    await bench.start(*factory(1))
    shadow, everything = Shadow(bench), (1 << bench.n) - 1
    # As weak as software can make it
    await bench.write(Reg.CTRL, RAW)
    await bench.write(Reg.MANUAL, 1)
    await bench.write(Reg.TRIM_STEP, 0x34)
    await bench.write(Reg.TMAX, 7)
    await bench.write(Reg.ENABLE, 0)
    await bench.write(Reg.MINLAPS, 0)
    await bench.write(Reg.LOCK, 1)
    assert await bench.peek(Reg.CTRL) == [AUTO] and await bench.peek(Reg.MANUAL) == [0]
    assert await bench.peek(Reg.CAL) == [everything] and dut.ready.value == 0
    await bench.finished()
    assert [s[1] for s in shadow.searches] == [1] * bench.n
    assert dut.usable.value == everything

    before = [shadow.trim(i) for i in range(bench.n)]
    for mode in (RAW, LAP):
        await bench.write(Reg.CTRL, mode | 0x40)
        assert await bench.peek(Reg.CTRL) == [AUTO]
    for address, value in ((Reg.TRIM_STEP, 0x34), (Reg.TRIM_CHOICE_A, 0x12), (Reg.TRIM_CHOICE_B, 0x12), (Reg.MANUAL, 3),
                           (Reg.ENABLE, 0), (Reg.TMAX, 7), (Reg.MINLAPS, 3), (Reg.LOCK, 0)):
        old = await bench.peek(address)
        await bench.write(address, value)
        await ClockCycles(dut.clk, 2000)
        await FallingEdge(dut.clk)
        assert await bench.peek(address) == old and dut.usable.value == everything
    assert before == [shadow.trim(i) for i in range(bench.n)]
    # RUN works, and the host sees no debug output
    await bench.write(Reg.CTRL, RUN)
    await shadow.until(lambda: dut.ready.value)
    assert dut.raw_bit.value == 0 and dut.raw_valid.value == 0 and dut.mon.value == 0


@cocotb.test(timeout_time=12, timeout_unit="ms")
async def lock_during_a_calibration(dut):
    """The old search is dropped, and the gate that was open closes."""
    bench = Trimmed(dut)
    await bench.start(*factory(1))
    shadow, everything, last = Shadow(bench), (1 << bench.n) - 1, bench.n - 1
    await bench.write(Reg.CTRL, RUN)
    await bench.write(Reg.CAL, FULL | 1 << last)
    await bench.finished()
    await shadow.until(lambda: dut.ready.value)
    await bench.write(Reg.CAL, 1)
    await ClockCycles(dut.clk, 3000)
    shadow.searches.clear()
    await bench.write(Reg.LOCK, 1)
    await FallingEdge(dut.clk)
    assert dut.usable.value == 0 and dut.ready.value == 0
    await bench.finished()
    assert [s[:2] for s in shadow.searches] == [(i, 1) for i in range(bench.n)]
    assert dut.usable.value == everything


@cocotb.test(timeout_time=12, timeout_unit="ms")
async def manual_and_tuner(dut):
    """CAL skips a racer in manual mode. Its trim can change next to a calibration."""
    bench = Trimmed(dut)
    await bench.start(*factory(1))
    shadow, last = Shadow(bench), bench.n - 1
    await bench.write(Reg.CTRL, RUN | last << 2)
    await bench.write(Reg.MANUAL, 1)
    await bench.write(Reg.TRIM_STEP, 0x21)
    await bench.write(Reg.TRIM_CHOICE_A, 0x34, 0x12)
    assert await bench.peek(Reg.TRIM_STEP, 3) == [0x21, 0x34, 0x12]
    await bench.write(Reg.IRQ, 0x0F)
    await bench.write(Reg.CAL, FULL | 1 << last)
    await ClockCycles(dut.clk, 100)
    await FallingEdge(dut.clk)
    assert not shadow.searches and await bench.peek(Reg.CAL) == [0] and await bench.peek(Reg.IRQ) == [8]
    if bench.n > 1:
        await bench.write(Reg.CAL, FULL | 1)
        await bench.write(Reg.TRIM_CHOICE_A, 0x77)
        await bench.finished()
        assert int(dut.usable.value) == 1 and {r[0] for r in shadow.results if r[1]} == {0}
        assert shadow.trim(last) == (1, 2, 0x1277)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def cal_in_other_direction(dut):
    """With the trim direction bit set, the steps go the other way."""
    bench = Trimmed(dut)
    await bench.start(*factory(1))
    bench.swapped = True
    for i in range(bench.n):
        bench.update(i)
    shadow = Shadow(bench)
    await bench.write(Reg.CTRL, 0x40)
    await bench.write(Reg.CAL, FULL | 1)
    await bench.finished()
    assert shadow.searches[0][3] == PASS and shadow.searches[0][2] < 30 and shadow.tuner.pol == 1


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def perfectly_matched_ring(dut):
    """Every race times out at first. The measurement ends early, and the tuner steps away."""
    bench = Trimmed(dut)
    racers = factory(1)
    for racer in racers:
        racer.offset_ps -= racer.mismatch(0, 0, 0xE270)
        assert abs(racer.mismatch(0, 0, 0xE270)) < 1e-9
    await bench.start(*racers)
    shadow = Shadow(bench)
    await bench.write(Reg.CAL, FULL | 1)
    await shadow.until(lambda: shadow.results)
    first = shadow.results[0][2]
    assert first.tmo == 9 and first.races < 30
    await shadow.until(lambda: shadow.trim(0) != (0, 0, 0xE270))
    assert shadow.trim(0) == (0, 1, 0xE270)     # Never a coarse step after timeouts
    await bench.finished()
    assert shadow.searches[0][3] == PASS and dut.usable.value == 1


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def trim_found_by_the_host(dut):
    """A good trim set by hand is accepted by a quick CAL and kept. A bad one is not used."""
    bench = Trimmed(dut)
    await bench.start(*factory(1))
    shadow = Shadow(bench)
    await bench.write(Reg.CAL, FULL | 1)
    await bench.finished()
    good = shadow.trim(0)
    step = (good.medium & 15) << 4 | good.coarse & 15
    await bench.write(Reg.MANUAL, 1)
    for trim, first in ((step, True), (0x34, False)):
        await bench.write(Reg.TRIM_STEP, 0x34)
        await bench.write(Reg.TRIM_STEP, trim, good.choice & 0xFF, good.choice >> 8)
        await bench.write(Reg.MANUAL, 0)
        await FallingEdge(dut.clk)
        assert dut.usable.value == 0        # Not before the chip has measured it
        shadow.searches.clear()
        await bench.write(Reg.CAL, 1)
        await bench.finished()
        assert dut.usable.value == 1 and (shadow.searches[0][2] == 1) == first
        assert (shadow.trim(0) == good) == first or not first
        await bench.write(Reg.MANUAL, 1)
