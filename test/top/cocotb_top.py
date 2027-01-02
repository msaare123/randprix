# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Normal operation with a random host and random racers. A seed always gives the same run."""
import random

import cocotb
from cocotb.triggers import FallingEdge, Timer

from chip import ALARM_PIN, Chip, irq_low
from model.mock_ring import Racer
from model.tuner import Tuner
from trng_regs import ID_VALUE, Irq, Mode, Reg, Status, usable

GOOD_PS = 0.364         # Mismatch for 1100 laps on average, for laps of 1 ns


def random_racer(rng, pattern):
    """Good with this choice pattern. Laps of 2 to 4 ns, and all else in proportion."""
    scale = rng.uniform(2, 4)
    choice = [rng.gauss(0, 0.75 * scale) for _ in range(16)]
    return Racer(offset_ps=GOOD_PS * scale - sum(c for i, c in enumerate(choice) if pattern >> i & 1),
                 choice_ps=choice, noise_ps=0.12 * scale, lap_ps=1000 * scale, close_ps=100 * scale,
                 coarse_ps=7 * scale, medium_ps=1.25 * scale)


async def start(dut, rng):
    """The start-up sequence, 6.7 in the datasheet."""
    chip, tuner, racers = Chip(dut), Tuner(), []
    for _ in chip.racers:
        tuner.start(None, full=True)            # Every racer is accepted at its first trim
        racers.append(random_racer(rng, tuner.trim.choice))
    await chip.start(*racers, khz=rng.choice([100, 400]), address=rng.randrange(4))
    assert await chip.read(Reg.ID) == [ID_VALUE]
    await chip.write(Reg.LOCK, 0x01)
    while (await chip.read(Reg.CAL))[0] & 0x0F:
        await Timer(100, "us")
    assert (await chip.read(Reg.STATUS))[0] == usable(chip.all_racers)
    await chip.write(Reg.CTRL, Mode.RUN)
    return chip


async def request(chip, rng, seen):
    """1 to 16 bytes after a random pause, 6.8 in the datasheet. Notes every STATUS in `seen`."""
    await Timer(rng.randrange(1, 300), "us")
    n = rng.randint(1, 16)
    while True:
        seen += await chip.read(Reg.STATUS)
        assert seen[-1] & (Status.ALARM | Status.VALID) != Status.ALARM | Status.VALID
        level = (await chip.read(Reg.LEVEL))[0]
        if seen[-1] & Status.ALARM and chip.dut.uo_out.value[ALARM_PIN]:
            assert level == 0, "an alarm empties the buffer"
        if level >= n:
            data = await chip.read(Reg.DATA, n)
            seen += await chip.read(Reg.STATUS)
            if not seen[-1] & (Status.ALARM | Status.UNDERFLOW):
                return data
            assert seen[-1] & Status.ALARM      # Only an alarm may empty the buffer
        await Timer(rng.randrange(1, 100), "us")


def check_fresh(data):
    runs = [tuple(data[i:i + 4]) for i in range(len(data) - 3)]
    assert len(set(runs)) == len(runs), "the same bytes came twice"


async def drift(ring, rng):
    """The edges of this ring become almost equally fast, so that its races time out."""
    mismatch = rng.uniform(-0.02, 0.02) * ring.lap_ps.value / 1000
    await Timer(rng.randrange(1, 800), "us")
    ring.offset_ps.value = ring.offset_ps.value - ring.mismatch_ps.value + mismatch


async def disturb(ring, rng, races):
    """From now on the laps alternate between 1002 and 1010, but only at the present trim. The
    spread looks good there, and the random bit is always the same. Notes in `races` if it was so."""
    sel, offset, noise = ring.sel.value, ring.offset_ps.value, ring.noise_ps.value
    others, distance = ring.mismatch_ps.value - offset, ring.lap_ps.value / 2 - ring.close_ps.value
    await Timer(rng.randrange(1, 800), "us")
    while True:
        await FallingEdge(ring.running)
        races.append(ring.sel.value == sel)
        laps = 1001.5 + 8 * (len(races) % 2)
        ring.offset_ps.value = distance / laps - others if races[-1] else offset
        ring.noise_ps.value = 0.0 if races[-1] else noise
        ring.miss_laps.value = 0.0


async def repair(dut, rng, failing, fault=drift):
    """The rings in `failing` get a fault while the host goes on. The chip must repair exactly these."""
    chip, data, seen = await start(dut, rng), [], []
    for i in failing:
        cocotb.start_soon(fault(chip.racers[i], rng))
    everything, out = chip.all_racers, 0
    while out != sum(1 << i for i in failing) or seen[-1] >> 4 != everything:
        data += await request(chip, rng, seen)
        out = 0
        for status in seen:
            out |= everything & ~(status >> 4)
        assert out & ~sum(1 << i for i in failing) == 0, "another racer failed"
    for _ in range(3):
        data += await request(chip, rng, seen)
    check_fresh(data)

    alarm = len(failing) == len(chip.racers)        # Nobody was left to give bits
    assert any(status & Status.ALARM for status in seen) == alarm
    assert await chip.read(Reg.IRQ) == [Irq.RACER | Irq.CAL_DONE | (Irq.ALARM if alarm else 0)]
    assert irq_low(dut)
    assert await chip.read(Reg.FAIL) == [0] and await chip.read(Reg.CAL) == [0]
    assert seen[-1] >> 4 == everything and dut.uo_out.value[ALARM_PIN] == 0


@cocotb.test(timeout_time=100, timeout_unit="ms")
@cocotb.parametrize(seed=[1])
async def top_happy_path(dut, seed):
    """Nothing fails."""
    rng, data, seen = random.Random(seed), [], []
    chip = await start(dut, rng)
    for _ in range(10):
        data += await request(chip, rng, seen)
        assert dut.uo_out.value[ALARM_PIN] == 0 and irq_low(dut) == 0
    assert {status & ~int(Status.VALID) for status in seen} == {usable(chip.all_racers)}
    assert await chip.read(Reg.FAIL) == [0]
    check_fresh(data)


# The repairs take minutes, so they run only on the chip with 3 racers, the one that is built

@cocotb.test(timeout_time=100, timeout_unit="ms")
@cocotb.parametrize(seed=[1])
async def top_one_repair(dut, seed):
    """One ring fails, and the others go on without an alarm."""
    if len(Chip(dut).racers) == 3:
        rng = random.Random(seed)
        await repair(dut, rng, [rng.randrange(3)])


@cocotb.test(timeout_time=100, timeout_unit="ms")
@cocotb.parametrize(seed=[1, 5])
async def top_more_repairs(dut, seed):
    """Two or three rings fail at about the same time. Seed 5 takes all three, so the output
    stops until one is back."""
    if len(Chip(dut).racers) == 3:
        rng = random.Random(seed)
        await repair(dut, rng, rng.sample(range(3), rng.randint(2, 3)))


@cocotb.test(timeout_time=100, timeout_unit="ms")
@cocotb.parametrize(seed=[1])
async def top_full_repair(dut, seed):
    """The quick search accepts the old trim, and the racer fails again. Only the full search
    of the second attempt gets it away from there."""
    if len(Chip(dut).racers) == 3:
        rng, races = random.Random(seed), []
        await repair(dut, rng, [rng.randrange(3)], lambda ring, rng: disturb(ring, rng, races))
        # Two health tests of 61 equal bits, and 256 races of the quick search between them
        assert races.count(True) >= 61 + 256 + 61 and not races[-1]
