# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""health_gate against its Python reference, with ready-made bits and verdicts."""
import random

import cocotb
import numpy as np
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly

from model.health_gate import CLOSED, FAILED, OPEN, TESTING, HealthGate
from model.stats import Result

# Repeats, but is equal to the bit two before only half the time
CLEAN = [0, 0, 0, 1, 0, 1, 1, 1] * 128
GOOD = Result(20_000, 300_000, 256, 0, 256)
WARN = Result(5_000, 300_000, 256, 0, 256)
FAIL = Result(4_000, 300_000, 256, 0, 256)


class Bench:
    def __init__(self, dut):
        self.dut, self.model, self.sent = dut, HealthGate(), 0

    async def start(self):
        dut = self.dut
        dut.rst_n.value = 0
        for name in ("close", "output_fail", "s_accept_valid", "s_spread_valid", "s_race_valid"):
            getattr(dut, name).value = 0
        dut.m_axis_tready.value = 1
        cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
        for _ in range(3):
            await FallingEdge(dut.clk)
        dut.rst_n.value = 1

    async def clock(self, bit=None, timeout=0, close=0, passed=0, rejected=0, spread=None, ready=1, output_fail=0):
        """One clock on the block and on the model. Returns True if the race was taken."""
        dut, model = self.dut, self.model
        dut.s_race_valid.value = bit is not None
        dut.s_race_bit.value = bit or 0
        dut.s_race_timeout.value = timeout
        dut.close.value, dut.m_axis_tready.value = close, ready
        dut.output_fail.value = output_fail
        dut.s_accept.value, dut.s_accept_valid.value = passed, passed or rejected
        dut.s_spread_valid.value = spread is not None
        dut.s_spread_warning.value = spread in (WARN, FAIL)
        dut.s_spread_fail.value = spread == FAIL
        await ReadOnly()
        taken, offered = bool(dut.s_race_ready.value), bool(dut.m_axis_tvalid.value)
        assert taken or (offered and not ready)     # Only an offered bit waits
        if close:
            model.calibrate()
        if output_fail:
            model.output_failed()
        if bit is not None and not timeout and taken:
            assert offered == model.bit(bit)
            if offered:
                assert dut.m_axis_tdata.value == bit
                self.sent += 1
        elif bit is None or timeout:
            assert not offered
            if bit is not None:
                model.timeout()
        if spread:
            model.spread(spread)
        if passed and not close:
            model.passed()
        elif rejected and not close and not passed:
            model.rejected()
        await FallingEdge(dut.clk)
        for name in ("healthy", "tune_fail", "health_fail", "spread_warning", "spread_fail"):
            assert getattr(dut, name).value == getattr(model, name), name
        assert dut.open.value == (model.state == OPEN)
        assert [CLOSED, TESTING, OPEN, FAILED][int(dut.state.value)] == model.status
        return taken

    async def bits(self, bits):
        for bit in bits:
            await self.clock(bit)

    async def opened(self):
        await self.clock(close=1)
        await self.clock(passed=1)
        await self.bits(CLEAN)
        assert self.dut.open.value == 1


def window(value, count):
    """1024 bits that start with value and hold it count times, with short runs."""
    others = set(np.linspace(1, 1022, 1024 - count).round().astype(int).tolist())
    return [1 - value if i in others else value for i in range(1024)]


@cocotb.test(timeout_time=100, timeout_unit="ms")
@cocotb.parametrize(seed=[1, 2, 3])
async def same_as_the_model(dut, seed):
    """Random bits of every quality, with all other events between them."""
    bench, rng = Bench(dut), random.Random(seed)
    await bench.start()
    # Each quality lasts long enough for a window or two
    seen, bit, last, before = set(), None, 0, 0
    ones, stay, lag, checks = 0.5, 0.5, 1, 0.02
    for _ in range(60_000):
        if rng.random() < 0.0005:
            checks = rng.choice([0, 0.02])      # Without them more bits are tested in a row
            ones, stay = rng.choice([0.5, 0.5, 0.5, 0.74, 0.26, 0.1, 0.9]), rng.choice([0, 0, 0, 0.98, 0.77, 0.23, 0.02])
            lag = rng.choice([1, 2])
        if bit is None and rng.random() < 0.8:
            old = last if lag == 1 else before
            bit = old ^ (rng.random() >= stay) if stay else int(rng.random() < ones)
            timeout = rng.random() < 0.02
            before, last = last, bit
        elif bit is None:
            last, before, timeout = rng.getrandbits(1), rng.getrandbits(1), 0
        closed, testing = bench.model.state == CLOSED, bench.model.state == TESTING
        taken = await bench.clock(
            bit, timeout, close=rng.random() < 0.0001, passed=closed and rng.random() < 0.02,
            rejected=closed and rng.random() < 0.01,
            # Only an open racer is checked, so never in the clock that opens the gate
            spread=None if testing or rng.random() >= checks else
            rng.choice([GOOD] * 5 + [WARN, WARN, FAIL, FAIL]),
            ready=rng.random() < 0.7, output_fail=rng.random() < 0.0001)
        if taken:
            bit = None
        m = bench.model
        seen.add((m.state, m.health_fail, m.spread_warning, m.spread_fail))
    states = {s[0] for s in seen}
    assert states == {"CLOSED", "TESTING", "OPEN"} and bench.sent > 5000
    assert [any(s[i] for s in seen) for i in (1, 2, 3)] == [True] * 3


@cocotb.test(timeout_time=10, timeout_unit="ms")
@cocotb.parametrize(value=[0, 1])
async def repetition_closes_at_61_not_60(dut, value):
    bench = Bench(dut)
    await bench.start()
    await bench.opened()
    await bench.bits([1 - value] + [value] * 60 + [1 - value] + [value] * 60)
    assert dut.open.value == 1 and dut.health_fail.value == 0 and bench.sent == 122
    await bench.bits([value])
    assert dut.open.value == 0 and dut.health_fail.value == 1 and bench.sent == 122


@cocotb.test(timeout_time=10, timeout_unit="ms")
@cocotb.parametrize(value=[0, 1])
async def timeouts_repeat_the_last_bit(dut, value):
    bench = Bench(dut)
    await bench.start()
    for opened in (0, 1):
        await bench.clock(close=1)
        for _ in range(100):
            await bench.clock(value, timeout=1)
        await bench.clock(passed=1)
        assert dut.health_fail.value == 0
        if opened:
            await bench.bits(CLEAN)
            await bench.bits([1 - value, value])
        for _ in range(60 - opened):
            await bench.clock(1 - value, timeout=1)
        assert dut.open.value == opened and dut.health_fail.value == 0
        await bench.clock(1 - value, timeout=1)
        assert dut.open.value == 0 and dut.health_fail.value == 1


@cocotb.test(timeout_time=10, timeout_unit="ms")
@cocotb.parametrize(value=[0, 1])
async def proportion_closes_at_793_not_792(dut, value):
    bench = Bench(dut)
    await bench.start()
    await bench.opened()
    # 792 in windows next to each other do not add up
    for bits in (window(value, 792), window(1 - value, 792)):
        await bench.bits(bits)
    assert dut.open.value == 1 and bench.sent == 2048
    await bench.bits(window(value, 793))
    assert dut.open.value == 0 and dut.health_fail.value == 1
    # Another 1024 clean bits do not open it, but a pass and 1024 more do
    await bench.bits(CLEAN * 3)
    assert dut.open.value == 0 and dut.health_fail.value == 1
    await bench.clock(passed=1)
    await bench.bits(CLEAN[:1023])
    assert dut.open.value == 0 and dut.health_fail.value == 0
    await bench.bits([1])
    assert dut.open.value == 1


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def spread_needs_two_in_a_row(dut):
    bench = Bench(dut)
    await bench.start()
    for results, warning, fail in (([WARN, GOOD, WARN, GOOD, WARN], 0, 0), ([WARN, WARN, GOOD], 1, 0),
                                   ([FAIL, WARN], 1, 0), ([FAIL, GOOD, FAIL], 0, 0),
                                   ([FAIL, FAIL], 0, 1), ([WARN, FAIL, FAIL], 1, 1)):
        await bench.opened()
        for result in results:
            await bench.clock(spread=result)
        assert (dut.spread_warning.value, dut.spread_fail.value, dut.open.value) == (warning, fail, not fail)


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def one_failure_sets_one_flag(dut):
    """A bit and a spread result that both fail in the same clock: the bit comes first."""
    bench = Bench(dut)
    await bench.start()
    await bench.opened()
    await bench.bits([1] * 59)
    await bench.clock(spread=FAIL)
    await bench.clock(1, spread=FAIL)
    assert dut.health_fail.value == 1 and dut.spread_fail.value == 0


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def close_drops_the_waiting_bit(dut):
    bench = Bench(dut)
    await bench.start()
    await bench.opened()
    assert not await bench.clock(1, ready=0)
    assert dut.m_axis_tvalid.value == 1
    assert await bench.clock(1, close=1, ready=0)       # Taken, but not sent
    assert bench.sent == 0 and dut.open.value == 0 and dut.health_fail.value == 0


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def pattern_limits(dut):
    """792 or 232 bits equal to the one two before pass, 793 or 231 fail, and so do 0101 and 0011."""
    bench = Bench(dut)
    await bench.start()
    for same, fails in ((792, 0), (793, 1), (232, 0), (231, 1), (0, 1)):
        await bench.opened()
        bits = [1, 1]                   # The last two of CLEAN
        differ = set(np.linspace(0, 1023, 1024 - same).round().astype(int).tolist())
        for i in range(1024):
            bits.append(bits[i] ^ (i in differ))
        await bench.bits(bits[2:])
        assert dut.health_fail.value == fails and dut.open.value == (not fails), same
    # All 1024 are equal: the counter is 0 again
    await bench.opened()
    await bench.bits([0, 1])
    await bench.clock(close=1)
    await bench.clock(passed=1)
    await bench.bits([0, 1] * 512)
    assert bench.model.same == 1024 and dut.health_fail.value == 1


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def output_failure(dut):
    """Fails an open gate at once, with the bit of that clock. Nothing else notices it."""
    bench = Bench(dut)
    await bench.start()
    await bench.clock(passed=1)
    await bench.clock(1, output_fail=1)
    assert dut.health_fail.value == 0
    await bench.opened()
    await bench.clock(1, output_fail=1, spread=FAIL)
    assert bench.sent == 0 and dut.health_fail.value == 1 and dut.healthy.value == 0
