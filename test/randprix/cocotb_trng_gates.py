# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""trng_core over many thousands of races: gates, spread check and stored results.

The rings are quick ones with ready-made lap counts, racer_quick.v. The Python
models follow every race that is taken, and every gate must agree with them.
"""
import random

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

from cocotb_trng_core import IDLE, LAP, RAW, RUN, Bench
from model.byte_fifo import ByteFifo
from model.combiner import alarm, combiner
from model.health_gate import HealthGate
from model.shift_reg import ShiftReg
from model.stats import ACC_TOP, SUM_TOP, Stats
from model.tuner import FAIL as GIVE_UP
from model.tuner import MEASURE, PASS, Trim, Tuner
from stream_check import holds
from trng_regs import Reg


class Output:
    """The shift register and the buffer behind it."""

    def __init__(self):
        self.reg, self.fifo = ShiftReg(), ByteFifo()

    def _move(self):
        if self.reg.valid and not self.fifo.full:
            self.fifo.push(int("".join(map(str, self.reg.read())), 2))

    def push(self, bit):
        self.reg.push(bit)
        self._move()

    def read(self):
        byte = self.fifo.read()
        self._move()
        return byte

    def clear(self):
        self.reg.clear()
        self.fifo.clear()


class Quick(Bench):
    @staticmethod
    def load(ring, laps, seed):
        ring.mean_laps.value, ring.sigma_laps.value, ring.win.value, ring.seed.value = laps, 10, 1, seed


class Shadow:
    """Follows every gate and stats with the models, from the races that are taken."""

    def __init__(self, bench):
        self.bench, self.dut, self.stats, self.waiting = bench, bench.dut, Stats(), None
        self.gates = [HealthGate() for _ in range(bench.n)]
        self.blocks = [self.dut.g_gate[i].health_gate_inst for i in range(bench.n)]
        self.test = HealthGate()    # Of the combined bits
        self.out, self.mixed = Output(), []       # Bits that the combiner must send
        self.min_usable = int(self.dut.MIN_USABLE.value)
        self.results = []           # (racer, for the tuner, result)
        self.tuner, self.searches = Tuner(), []     # (racer, full, measurements, verdict)
        cocotb.start_soon(self._searches())
        self.sent = [0] * bench.n
        for i in range(bench.n):
            cocotb.start_soon(self._races(i))
            cocotb.start_soon(self._closes(i))
            block, channel, clk = self.blocks[i], bench.channels[i], self.dut.clk
            cocotb.start_soon(holds(clk, block.m_axis_tvalid, block.m_axis_tready, block.m_axis_tdata,
                                    withdrawn=lambda b=block: b.close.value or b.output_fail.value or not b.open.value))
            cocotb.start_soon(holds(clk, channel.m_valid, channel.m_ready, channel.m_laps,
                                    channel.m_winner, channel.m_timeout))
        cocotb.start_soon(self._output())
        cocotb.start_soon(self._output_fails())
        cocotb.start_soon(self._output_starts())
        cocotb.start_soon(self._requests())
        cocotb.start_soon(self._results())

    def taking_part(self):
        enable = int(self.dut.enable.value)
        return [g.state == "OPEN" and enable >> i & 1 for i, g in enumerate(self.gates)]

    def alarm(self):
        enable = int(self.dut.enable.value)
        return alarm([g.healthy for g in self.gates], [enable >> i & 1 for i in range(self.bench.n)],
                     self.min_usable)

    async def _output(self):
        """Every bit of the combiner is the XOR of the present bits of all usable racers."""
        dut = self.dut
        while True:
            await RisingEdge(dut.mix_valid)
            await Timer(1, "ns")
            part = self.taking_part()       # Before a gate that opens in this clock
            await FallingEdge(dut.clk)
            if not dut.mix_valid.value:
                continue
            assert int(dut.mode.value) == RUN
            offers = [c.m_valid.value and not c.m_timeout.value for c in self.bench.channels]
            bits = [int(c.m_laps.value) >> 1 & 1 for c in self.bench.channels]
            _, valid, data = combiner(part, offers, bits, self.min_usable)
            assert valid and dut.mix_data.value == data
            await Timer(1, "ns")            # A read in the same clock comes first
            self.mixed.append(data)
            self.out.push(data)
            self.test.bit(data)
            await RisingEdge(dut.clk)
            await Timer(1, "ns")
            assert dut.output_fail.value == self.test.health_fail

    async def _output_starts(self):
        """Without a usable racer the output test starts again."""
        dut = self.dut
        while True:
            await FallingEdge(dut.clk)
            if not int(dut.usable.value):
                self.test.passed()

    async def _output_fails(self):
        """All usable racers fail, and nothing stays in the buffer."""
        dut = self.dut
        while True:
            await RisingEdge(dut.output_fail)
            await Timer(2, "ns")
            for gate, part in zip(self.gates, self.taking_part()):
                if part:
                    gate.output_failed()
            self.out.clear()
            await FallingEdge(dut.clk)
            await FallingEdge(dut.clk)
            assert not int(dut.usable.value) and not int(dut.level.value) and not dut.byte_valid.value

    async def _closes(self, i):
        while True:
            await RisingEdge(self.blocks[i].close)
            await Timer(1, "ns")            # Not a glitch
            if self.blocks[i].close.value:
                self.gates[i].calibrate()

    def trim(self, racer):
        channel = self.bench.channels[racer]
        return Trim(channel.trim_coarse.value.to_signed(), channel.trim_medium.value.to_signed(),
                    int(channel.trim_choice.value))

    async def _searches(self):
        dut = self.dut
        while True:
            await RisingEdge(dut.search_req_valid)
            await FallingEdge(dut.clk)
            if dut.search_req_valid.value and dut.search_req_ready.value:
                self.tuner.pol, self.tuner.min_laps = int(dut.trim_dir.value), int(dut.min_laps.value)
                self.full = int(dut.search_req_full.value)
                self.count = 0
                self.tuner.start(self.trim(int(dut.tuned_racer.value)), self.full)

    async def _requests(self):
        dut = self.dut
        while True:
            await RisingEdge(dut.stats_inst.busy_reg)
            await Timer(1, "ns")
            self.racer = int(dut.meas_racer.value)
            self.tuning = int(dut.meas_for_tuner_reg.value)
            assert self.gates[self.racer].state == ("CLOSED" if self.tuning else "OPEN")
            self.stats.start(skip=4 if self.tuning else 1, stop_early=self.tuning)
            if self.tuning:
                assert self.trim(self.racer) == self.tuner.trim
            self.waiting = None
            await FallingEdge(dut.stats_inst.busy_reg)
            self.stats.busy = False

    async def _results(self):
        dut = self.dut
        while True:
            await RisingEdge(dut.meas_res_valid)
            await FallingEdge(dut.clk)
            while dut.meas_res_valid.value and not dut.meas_res_ready.value:
                await FallingEdge(dut.clk)
            if not dut.meas_res_valid.value:
                continue
            await Timer(1, "ns")            # A bit in the same clock comes first
            result, gate = self.waiting, self.gates[self.racer]
            assert (min(int(dut.meas_res_acc.value), ACC_TOP), min(int(dut.meas_res_sum.value), SUM_TOP),
                    dut.meas_res_winner.value, dut.meas_res_tmo.value) == (
                result.acc, result.sum, result.winner, result.tmo)
            self.results.append((self.racer, self.tuning, result))
            gate.min_laps = int(dut.min_laps.value)
            if self.tuning:
                self.count += 1
                self.tuner.min_laps = int(dut.min_laps.value)
                verdict = self.tuner.decide(result)
                assert dut.search_res_valid.value == (verdict != MEASURE)
                if verdict == PASS:
                    gate.passed()
                elif verdict == GIVE_UP and dut.cal_res_valid.value:
                    gate.rejected()
                if verdict != MEASURE:
                    self.searches.append((self.racer, self.full, self.count, verdict))
            else:
                gate.spread(result)

    async def _races(self, i):
        dut, channel, block, gate = self.dut, self.bench.channels[i], self.blocks[i], self.gates[i]
        while True:
            await RisingEdge(channel.m_valid)
            await FallingEdge(dut.clk)
            while not channel.m_ready.value:
                await FallingEdge(dut.clk)
            laps, winner, timeout = (int(getattr(channel, f"m_{f}").value)
                                     for f in ("laps", "winner", "timeout"))
            passed = not timeout and gate.bit(laps >> 1 & 1)
            if timeout:
                gate.timeout()
            assert block.m_axis_tvalid.value == passed
            if passed and int(dut.mode.value) == RUN and self.taking_part()[i]:
                # Taken, so it is in the output, unless too few take part
                assert dut.mix_valid.value == (sum(self.taking_part()) >= self.min_usable)
            self.sent[i] += passed
            if self.stats.busy and self.racer == i:
                self.waiting = self.stats.race(laps, winner, timeout)
            await FallingEdge(dut.clk)
            # A gate that is told to close is open for the rest of that clock
            assert (block.open.value and not block.close.value and not block.output_fail.value) == (gate.state == "OPEN")
            if block.output_fail.value:
                await FallingEdge(dut.clk)          # Sets the flags at the end of this clock
            for flag in ("health_fail", "tune_fail", "spread_warning", "spread_fail"):
                assert getattr(block, flag).value == getattr(gate, flag)
            assert block.healthy.value == gate.healthy
            # Nor if the model is one clock ahead, because another result is taken now
            taken = int(dut.race_ready.value) & int(dut.race_valid.value)
            if not any(b.close.value or b.output_fail.value for b in self.blocks) and not taken:
                assert dut.alarm.value == self.alarm()

    async def until(self, condition):
        while not condition():
            await ClockCycles(self.dut.clk, 20)
        await FallingEdge(self.dut.clk)

    async def open(self, racer, mode=RUN):
        """Opens the gate. These rings are good, so the first measurement passes."""
        await self.bench.write(Reg.CTRL, mode | racer << 2)
        await self.bench.write(Reg.CAL, 1 << racer)
        await self.until(lambda: int(self.dut.usable.value) >> racer & 1)


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def gates_and_spread_check(dut):
    """All gates open, and each racer is checked in turn. One drifts away: first the
    warning, then the failure, and a new measurement repairs it."""
    bench = Quick(dut)
    await bench.start(1100)
    shadow, last = Shadow(bench), bench.n - 1
    for racer in range(bench.n):
        await shadow.open(racer)
    shadow.results.clear()
    await shadow.until(lambda: len(shadow.results) >= 2 * bench.n)
    order = [r[0] for r in shadow.results[:2 * bench.n]]
    assert order[:bench.n] == order[bench.n:] and len(set(order)) == bench.n
    assert not any(r[1] for r in shadow.results)
    assert await bench.peek(Reg.FAIL) == [0] and await bench.peek(Reg.SPREAD) == [0]
    assert min(shadow.sent) > 0

    ring, bit = bench.channels[last].racer_inst, 1 << last
    ring.mean_laps.value = 715              # Between 681 and 754
    await shadow.until(lambda: shadow.gates[last].spread_warning)
    assert await bench.peek(Reg.SPREAD) == [bit]
    assert dut.usable.value == (1 << bench.n) - 1 and await bench.peek(Reg.IRQ) == [0x0A]
    ring.mean_laps.value = 600
    await shadow.until(lambda: shadow.gates[last].spread_fail)
    assert await bench.peek(Reg.SPREAD) == [bit | bit << 4]
    # The alarm rises only if there is no other racer
    assert (await bench.peek(Reg.STATUS))[0] & ~1 == ((1 << bench.n) - 1 - bit) << 4 | (0x06 if bench.n == 1 else 0x02)
    # The racer is not checked any more, and not accepted as it is
    shadow.results.clear()
    await bench.write(Reg.CAL, bit)
    await shadow.until(lambda: any(r[1] for r in shadow.results))
    assert await bench.peek(Reg.SPREAD) == [bit | bit << 4] and not int(dut.usable.value) & bit
    ring.mean_laps.value = 1100
    await shadow.until(lambda: int(dut.usable.value) & bit)
    assert await bench.peek(Reg.SPREAD) == [0] and (await bench.peek(Reg.STATUS))[0] & ~1 == ((1 << bench.n) - 1) << 4


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def equal_racers(dut):
    """Two racers that give equal bits cancel each other. Each one alone looks perfect, but the
    output test fails both, and a calibration repairs them."""
    bench = Quick(dut)
    if bench.n == 1:
        return
    await bench.start(1100)
    shadow = Shadow(bench)
    await bench.write(Reg.ENABLE, 3)
    for racer in (0, 1):
        await shadow.open(racer)
    sent = len(shadow.mixed)
    await shadow.until(lambda: len(shadow.mixed) > sent + 200)
    assert await bench.peek(Reg.FAIL) == [0]
    # Both start their next race together, and get the same laps from now on
    await RisingEdge(dut.mix_valid)
    await FallingEdge(dut.clk)
    for racer in (0, 1):
        bench.channels[racer].racer_inst.seed.value = 77
    await shadow.until(lambda: dut.alarm.value)
    assert shadow.mixed[-61:] == [0] * 61
    assert await bench.peek(Reg.FAIL) == [3] and await bench.peek(Reg.LEVEL) == [0]
    assert int(dut.usable.value) == 0
    bench.channels[1].racer_inst.seed.value = 78
    for racer in (0, 1):
        await shadow.open(racer)
    sent = len(shadow.mixed)
    await shadow.until(lambda: len(shadow.mixed) > sent + 1100)
    assert await bench.peek(Reg.FAIL) == [0] and not dut.alarm.value


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def stuck_racer(dut):
    """A ring that repeats itself is stopped after 61 bits, and the others go on."""
    bench = Quick(dut)
    await bench.start(1100)
    shadow, last = Shadow(bench), bench.n - 1
    for racer in range(bench.n):
        await shadow.open(racer)
    ring = bench.channels[last].racer_inst
    ring.sigma_laps.value = 0
    sent = shadow.sent[last]
    await shadow.until(lambda: shadow.gates[last].health_fail)
    assert 50 < shadow.sent[last] - sent < 80
    assert await bench.peek(Reg.FAIL) == [1 << last]
    assert dut.usable.value == (1 << bench.n) - 1 - (1 << last) and dut.irq_low.value == 1
    # Its check was dropped, so the others are still checked
    shadow.results.clear()
    if bench.n > 1:
        await shadow.until(lambda: len(shadow.results) >= 2 * last)
        assert {r[0] for r in shadow.results} == set(range(last))
    else:
        await ClockCycles(dut.clk, 3000)
        assert not shadow.results and dut.stats_inst.busy_reg.value == 0


@cocotb.test(timeout_time=20, timeout_unit="ms")
@cocotb.parametrize(measured=[0, 1, 2])
async def only_timeouts(dut, measured):
    """A racer that gives no bits fails, and nobody waits for it for ever."""
    bench = Quick(dut)
    await bench.start(1100)
    if measured >= bench.n:
        return
    shadow, last = Shadow(bench), bench.n - 1
    for racer in range(bench.n):
        await shadow.open(racer)
    await shadow.until(lambda: dut.stats_inst.busy_reg.value and int(dut.meas_racer.value) == measured)
    bench.channels[last].racer_inst.max_laps.value = 0
    await shadow.until(lambda: shadow.gates[last].health_fail)
    assert await bench.peek(Reg.FAIL) == [1 << last] and int((await bench.peek(Reg.IRQ))[0]) & 1
    if bench.n == 1:
        assert dut.alarm.value == 1
        return
    sent = len(shadow.mixed)
    shadow.results.clear()
    await shadow.until(lambda: len(shadow.mixed) > sent + 100 and len(shadow.results) >= 2 * last)
    assert dut.alarm.value == 0 and {r[0] for r in shadow.results} == set(range(last))


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def only_timeouts_after_the_search(dut):
    """The gate can not open, so the calibration ends with a failure, and the next one starts."""
    bench = Quick(dut)
    await bench.start(1100)
    shadow, last = Shadow(bench), bench.n - 1
    await bench.write(Reg.CAL, (1 << bench.n) - 1)
    await shadow.until(lambda: shadow.gates[0].state == "TESTING")
    bench.channels[0].racer_inst.max_laps.value = 0
    await shadow.until(lambda: not int(dut.cal_pending.value))
    assert await bench.peek(Reg.FAIL) == [1]
    assert int(dut.usable.value) == (1 << bench.n) - 2


@cocotb.test(timeout_time=20, timeout_unit="ms")
@cocotb.parametrize(inhibit=[0, 1])
async def trim_while_the_result_waits(dut, inhibit):
    """The result of racer 0 waits for a bit of another one. A new trim drops it, so
    the next byte from the host is taken, although that bit never comes."""
    bench = Quick(dut)
    await bench.start(1100)
    if bench.n == 1:
        return
    shadow, first, other = Shadow(bench), bench.channels[0], bench.channels[-1]
    for racer in reversed(range(bench.n)):
        await shadow.open(racer)
    other.racer_inst.max_laps.value = 0
    while not (first.m_valid.value and not first.m_ready.value and other.racer_inst.running.value):
        await FallingEdge(dut.clk)
    dut.inhibit.value = inhibit
    await bench.write(Reg.MANUAL, 1)
    assert first.m_valid.value and not first.m_ready.value
    await bench.write(Reg.TRIM_STEP, 0x21)
    assert await bench.write(Reg.TRIM_STEP) < 1000
    assert await bench.peek(Reg.TRIM_STEP) == [0x21] and not int(dut.usable.value) & 1


async def read_random(bench, shadow, n, rng):
    """n valid bytes, each one the oldest that the model has, read once."""
    dut = bench.dut
    await bench.write(Reg.DATA)
    for _ in range(n):
        while not dut.ready.value:
            await FallingEdge(dut.clk)
        await ClockCycles(dut.clk, rng.choice([1, 9, 40, 300]))
        await FallingEdge(dut.clk)
        want = shadow.out.read()            # Before a bit that comes in the same clock
        assert await bench.read() == want


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def output_of_run(dut):
    """The XOR of all usable racers, then of the ones that are left, then nothing."""
    bench, rng = Quick(dut), random.Random(1)
    await bench.start(1100)
    shadow = Shadow(bench)
    await bench.write(Reg.CTRL, RUN)
    for racer in range(bench.n):
        assert dut.alarm.value == (racer < shadow.min_usable)
        await shadow.open(racer)
    assert dut.alarm.value == 0
    await read_random(bench, shadow, 40, rng)
    everything = (1 << bench.n) - 1
    for enable in range(1, everything) if shadow.min_usable == 1 else ():
        await bench.write(Reg.ENABLE, enable)       # Switched off, but its gate is still open
        await read_random(bench, shadow, 20, rng)
    await bench.write(Reg.ENABLE, everything)
    await read_random(bench, shadow, 20, rng)
    # One after another gets stuck
    for racer in range(bench.n):
        bench.channels[racer].racer_inst.sigma_laps.value = 0
        await shadow.until(lambda: shadow.gates[racer].health_fail)
        left = bench.n - 1 - racer
        if left >= shadow.min_usable:
            assert dut.alarm.value == 0
            await read_random(bench, shadow, 40, rng)
            continue
        assert dut.alarm.value == 1 and dut.ready.value == 0
        shadow.out.clear()
        sent = len(shadow.mixed)
        await ClockCycles(dut.clk, 3000)
        await FallingEdge(dut.clk)
        assert dut.ready.value == 0 and len(shadow.mixed) == sent
        assert await bench.peek(Reg.DATA) == [0]
        assert (await bench.peek(Reg.STATUS))[0] & 0x0F == 0x0E       # Underflow, alarm, failure
        assert (await bench.peek(Reg.IRQ))[0] & 0x05 == 0x05
    # Repaired, it continues with new bits only
    for racer in range(bench.n):
        bench.channels[racer].racer_inst.sigma_laps.value = 10
        await shadow.open(racer)
    assert dut.alarm.value == 0
    await read_random(bench, shadow, 20, rng)
    # Other modes send nothing of it. In RAW the racers do not wait for each other
    await bench.write(Reg.CTRL, RAW)
    await FallingEdge(dut.clk)
    sent = len(shadow.mixed)
    await bench.data(20)
    assert len(shadow.mixed) == sent
    await bench.write(Reg.CTRL, IDLE)
    await FallingEdge(dut.clk)
    assert dut.ready.value == 0
    await bench.write(Reg.CTRL, LAP)
    await ClockCycles(dut.clk, 1000)
    assert len(shadow.mixed) == sent and dut.ready.value == 1


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def what_closes_a_gate(dut):
    """A new trim and a calibration do. ENABLE, IDLE and manual mode do not."""
    bench = Quick(dut)
    await bench.start(1100)
    shadow = Shadow(bench)
    await shadow.open(0)
    await bench.write(Reg.ENABLE, 0)
    await FallingEdge(dut.clk)
    assert dut.usable.value == 0 and int(dut.open.value) == 1
    await ClockCycles(dut.clk, 500)
    await FallingEdge(dut.clk)
    assert dut.stats_inst.busy_reg.value == 0
    await bench.write(Reg.ENABLE, 1)
    await FallingEdge(dut.clk)
    assert dut.usable.value == 1
    await bench.write(Reg.CTRL, IDLE)
    await ClockCycles(dut.clk, 500)
    assert not any(bench.running())         # Not even for a spread check
    await FallingEdge(dut.clk)
    await bench.write(Reg.CTRL, RUN)
    assert dut.usable.value == 1
    # A calibration that manual mode ends leaves the gate closed
    await bench.write(Reg.CAL, 1)
    await ClockCycles(dut.clk, 3)
    await FallingEdge(dut.clk)
    assert dut.usable.value == 0 and dut.cal_pending.value == 1
    await bench.write(Reg.MANUAL, 1)
    await ClockCycles(dut.clk, 3000)
    await FallingEdge(dut.clk)
    assert int(dut.open.value) == 0 and dut.cal_pending.value == 0
    await bench.write(Reg.MANUAL, 0)
    await shadow.open(0)
    await bench.write(Reg.MANUAL, 1)
    await ClockCycles(dut.clk, 500)
    await FallingEdge(dut.clk)
    assert dut.usable.value == 1
    await bench.write(Reg.TRIM_STEP, 1)
    await ClockCycles(dut.clk, 500)
    await FallingEdge(dut.clk)
    assert int(dut.open.value) == 0 and dut.stats_inst.busy_reg.value == 0
    # Bit 1 does nothing, so the host cannot open it from manual mode
    await bench.write(Reg.MANUAL, 3)
    await ClockCycles(dut.clk, 3000)
    await FallingEdge(dut.clk)
    assert int(dut.open.value) == 0 and await bench.peek(Reg.MANUAL) == [1]
    assert await bench.peek(Reg.FAIL) == [0]


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def calibration_drops_a_check(dut):
    """In LAP nobody reads, so a check of this racer stalls. The tuner still starts on the other."""
    bench = Quick(dut)
    await bench.start(1100)
    shadow = Shadow(bench)
    await shadow.open(0)
    await bench.write(Reg.CTRL, LAP)
    await shadow.until(lambda: dut.stats_inst.busy_reg.value)
    await ClockCycles(dut.clk, 2000)
    await FallingEdge(dut.clk)
    assert dut.stats_inst.busy_reg.value == 1 and dut.meas_for_tuner_reg.value == 0
    await bench.write(Reg.CAL, 1 << bench.n - 1)
    await ClockCycles(dut.clk, 8)
    await FallingEdge(dut.clk)
    assert dut.stats_inst.busy_reg.value == 1 and dut.meas_for_tuner_reg.value == 1


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def records_during_a_check(dut):
    """The host gets every race in LAP, also those that the spread check uses."""
    bench = Quick(dut)
    await bench.start(1100)
    shadow = Shadow(bench)
    for racer in range(bench.n):
        await shadow.open(racer)
    shadow.results.clear()
    await bench.ctrl(LAP)
    data = await bench.data(1400)
    seen = [data[i] << 8 | data[i + 1] for i in range(0, len(data), 2)]
    log = [t << 15 | w << 14 | laps for t, w, laps, _ in bench.log[0]]
    assert seen == log[:700] and any(r[0] == 0 for r in shadow.results)


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def min_laps_decides(dut):
    """1100 laps are enough at level 0, but not at level 1."""
    bench = Quick(dut)
    await bench.start(1100)
    shadow = Shadow(bench)
    await bench.write(Reg.MINLAPS, 1)
    await bench.write(Reg.CTRL, RUN)
    await bench.write(Reg.CAL, 1)
    await shadow.until(lambda: shadow.results)
    await ClockCycles(dut.clk, 100)
    assert shadow.gates[0].state == "CLOSED"
    await FallingEdge(dut.clk)
    await bench.write(Reg.MINLAPS, 0)           # The next measurement passes
    await shadow.until(lambda: dut.usable.value)
    # Level 3 needs 1418 laps while running
    await bench.write(Reg.MINLAPS, 3)
    await shadow.until(lambda: shadow.gates[0].spread_fail)
    assert dut.usable.value == 0


@cocotb.test(timeout_time=60, timeout_unit="ms")
async def alarm_rules(dut):
    """A calibration alone is no alarm. A failed one and a disabled racer are."""
    bench = Quick(dut)
    await bench.start(1100)
    shadow = Shadow(bench)
    # RAW works during the alarm
    await bench.write(Reg.CTRL, RAW)
    await shadow.until(lambda: dut.ready.value)
    assert dut.alarm.value == 1
    for racer in range(bench.n):
        await shadow.open(racer)
    assert dut.alarm.value == 0
    everything = (1 << bench.n) - 1
    if shadow.min_usable == bench.n:
        await bench.write(Reg.ENABLE, 0)
        await FallingEdge(dut.clk)
        assert dut.alarm.value == 1 and dut.ready.value == 0
        await bench.write(Reg.ENABLE, everything)
        await FallingEdge(dut.clk)
        assert dut.alarm.value == 0
    for racer in range(bench.n):
        await bench.write(Reg.IRQ, 0x0F)
        bench.channels[racer].racer_inst.mean_laps.value = 500
        await bench.write(Reg.CAL, 1 << racer)
        await ClockCycles(dut.clk, 2000)
        await FallingEdge(dut.clk)
        assert not int(dut.usable.value) >> racer & 1
        assert dut.alarm.value == 0
        await shadow.until(lambda: not dut.cal_pending.value)
        left = bench.n - 1 - racer
        assert dut.alarm.value == (left < shadow.min_usable)
        assert (await bench.peek(Reg.FAIL))[0] >> 4 + racer == 1
        if left < shadow.min_usable:
            assert (await bench.peek(Reg.IRQ))[0] & 4
            break
