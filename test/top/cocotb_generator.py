# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""The generator, on the whole chip."""
import cocotb
from cocotb.triggers import FallingEdge, Timer

from chip import ALARM_PIN, DEBUG_PINS, INHIBIT, READY_PIN, Chip, irq_low, quick_racer
from i2c_host import Nack
from model.mock_ring import Racer
from model.tuner import Tuner
from trng_regs import ADDRESS, ID_VALUE, TMAX_RESET, Ctrl, Irq, Mode, Reg, Status, select, usable


@cocotb.test(timeout_time=20, timeout_unit="ms")
@cocotb.parametrize(address=[0, 1, 2, 3])
async def registers(dut, address):
    """Address pins, ID, the reset values, and a write."""
    chip = Chip(dut)
    n = len(chip.racers)
    await chip.start(address=address)
    assert dut.uo_out.value == 1 << ALARM_PIN and dut.uio_oe.value == 0 and dut.uio_out.value == 0
    assert await chip.read(Reg.ID) == [ID_VALUE]
    assert await chip.read(Reg.CONFIG) == [0x08 | n]
    assert await chip.read(Reg.CTRL, 2) == [Mode.IDLE, Status.ALARM]
    assert await chip.read(Reg.CAL, 9) == [0, (1 << n) - 1, 0, 0, 0, 0, 0, 0, TMAX_RESET]
    await chip.write(Reg.TMAX, 99)
    assert await chip.read(Reg.TMAX) == [99]
    try:
        await chip.host.write(ADDRESS | address ^ 1, [Reg.TMAX, 1])
    except Nack:
        pass
    else:
        raise AssertionError("ACK for another address")
    assert await chip.read(Reg.TMAX) == [99] and chip.stopped()


@cocotb.test(timeout_time=50, timeout_unit="ms")
@cocotb.parametrize(racer=[0, 1])
async def lap_records(dut, racer):
    """Every race of one racer, over I2C at 400 kHz, with a trim change."""
    chip, log = Chip(dut), []
    await chip.start(Racer(offset_ps=-6.0, noise_ps=3.0), Racer(offset_ps=9.0, noise_ps=2.0))
    if racer >= len(chip.racers):
        return
    cocotb.start_soon(chip.results(racer, log))
    await chip.write(Reg.CTRL, Mode.LAP | select(racer))

    async def records(n):
        data = []
        while len(data) < 2 * n:
            if dut.uo_out.value[READY_PIN]:
                data += await chip.read(Reg.DATA)
            else:
                await Timer(1, "us")
        return [data[i] << 8 | data[i + 1] for i in range(0, len(data), 2)]

    assert await records(25) == log[:25]
    await chip.write(Reg.MANUAL, 1)
    await chip.write(Reg.TRIM_STEP, 0x04)      # Coarse 4: 112 ps per lap
    assert await chip.read(Reg.TRIM_STEP, 3) == [0x04, 0, 0]
    seen = await records(5)
    assert all(10 < (r & 0x3FFF) < 25 and r >> 14 == 1 for r in seen), seen
    await chip.write(Reg.TMAX, 5)      # 400 ns, too short for any race
    await chip.write(Reg.TRIM_STEP, 0x00)      # Starts again with a whole record
    assert await records(3) == [1 << 15] * 3


@cocotb.test(timeout_time=50, timeout_unit="ms")
async def raw_bytes_and_pins(dut):
    """RAW bytes in one long read at 100 kHz, and the ready and debug pins."""
    chip, log, pins, laps = Chip(dut), [], [], [0]
    await chip.start(Racer(offset_ps=-12.0, noise_ps=4.0), khz=100)

    async def pin():
        while True:
            await FallingEdge(dut.clk)
            value = int(dut.uo_out.value)
            if value & 0x80:
                pins.append(value >> 6 & 1)
            laps[0] |= value & 0x0F

    cocotb.start_soon(pin())
    cocotb.start_soon(chip.results(0, log))
    await chip.write(Reg.CTRL, Mode.RAW)
    await Timer(60, "us")
    assert dut.uo_out.value[READY_PIN] == 1
    bits = [int(b) for byte in await chip.read(Reg.DATA, 20) for b in f"{byte:08b}"]
    assert bits == [r >> 1 & 1 for r in log[:160]] == pins[:160]
    assert 0 < sum(bits) < 160 and laps[0] == chip.all_racers
    assert not (await chip.read(Reg.STATUS))[0] & Status.UNDERFLOW
    # Nothing of this is seen in RUN, although the rings run
    await chip.write(Reg.CTRL, Mode.RUN)
    pins.clear()
    laps[0] = 0
    log.clear()
    await Timer(100, "us")
    assert len(log) > 20 and not pins and laps[0] == 0 and dut.uo_out.value == 1 << ALARM_PIN
    assert await chip.read(Reg.DATA) == [0x00]


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def health(dut):
    """A calibration that passes and 1024 clean bits make a racer usable. A stuck ring
    ends that at once, and pulls the IRQ pin."""
    chip = Chip(dut)
    # Laps of 1 ns, to be quick, with an average of 1100 of them
    await chip.start(quick_racer())
    racer = len(chip.racers) - 1
    ring = chip.racers[racer]
    await chip.write(Reg.ENABLE, 1 << racer)
    await chip.write(Reg.CTRL, Mode.RUN | select(racer))
    await chip.write(Reg.CAL, 1 << racer)      # Quick: the present trim is good
    assert await chip.read(Reg.STATUS) == [Status.ALARM]
    while (await chip.read(Reg.CAL))[0]:
        await Timer(20, "us")
    status = (await chip.read(Reg.STATUS))[0]
    assert await chip.read(Reg.TRIM_STEP, 3) == [0, 0, 0]
    assert status & ~int(Status.VALID) == usable(1 << racer) and irq_low(dut) == 0 and dut.uo_out.value[ALARM_PIN] == 0
    # Random bytes at 400 kHz, one per 8 races
    data = await chip.read(Reg.DATA, 24)
    assert len(set(data)) > 12 and (await chip.read(Reg.STATUS))[0] == usable(1 << racer) | Status.VALID
    assert int(dut.uo_out.value) & DEBUG_PINS == 0         # Nothing of them on the debug pins
    ring.noise_ps.value = ring.miss_laps.value = 0.0
    while not dut.uio_oe.value[0]:
        await Timer(1, "us")
    assert await chip.read(Reg.FAIL) == [1 << racer]
    assert await chip.read(Reg.IRQ) == [Irq.RACER | Irq.ALARM | Irq.CAL_DONE]
    assert await chip.read(Reg.STATUS) == [Status.CAL_NEEDED | Status.ALARM]


@cocotb.test(timeout_time=30, timeout_unit="ms")
async def lock(dut):
    """LOCK calibrates all racers by itself, then RUN gives random bytes. RAW is blocked."""
    chip, tuner = Chip(dut), Tuner()
    # Quick laps again. The search needs one medium step up
    steps = {"coarse_ps": 7.0, "medium_ps": 1.25}
    await chip.start(Racer(offset_ps=0.364 - 1.25, noise_ps=0.12, lap_ps=1000.0, close_ps=100.0, **steps))
    everything = chip.all_racers
    await chip.write(Reg.IRQ_EN, Irq.CAL_DONE)
    await chip.write(Reg.LOCK, 0x01)
    assert await chip.read(Reg.CAL) == [everything] and await chip.read(Reg.CTRL) == [Ctrl.AUTO_CAL]
    while not dut.uio_oe.value[0]:          # Calibration finished
        await Timer(10, "us")
    assert await chip.read(Reg.CAL) == [0] and await chip.read(Reg.IRQ) == [Irq.CAL_DONE]
    await chip.write(Reg.IRQ, Irq.CAL_DONE)
    assert await chip.read(Reg.IRQ) == [0] and dut.uio_oe.value[0] == 0
    assert await chip.read(Reg.STATUS) == [usable(everything)] and await chip.read(Reg.FAIL) == [0]
    for racer in range(len(chip.racers)):
        await chip.write(Reg.CTRL, Mode.RAW | select(racer))
        assert await chip.read(Reg.CTRL) == [Ctrl.AUTO_CAL | select(racer)]
        tuner.start(None, full=True)        # Another pattern for each
        assert await chip.read(Reg.TRIM_STEP, 3) == [0x10, *tuner.trim.choice.to_bytes(2, "little")]
        await chip.write(Reg.MANUAL, 0x03)
        await chip.write(Reg.TRIM_STEP, 0x34)
        assert await chip.read(Reg.TRIM_STEP) == [0x10] and await chip.read(Reg.MANUAL) == [0]
    await Timer(20, "us")
    assert chip.stopped()
    await chip.write(Reg.CTRL, Mode.RUN)
    await Timer(100, "us")
    data = await chip.read(Reg.DATA, 16)
    assert len(set(data)) > 8 and int(dut.uo_out.value) & DEBUG_PINS == 0


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def settings(dut):
    """The settings that no other test here writes."""
    chip = Chip(dut)
    await chip.start()
    await chip.write(Reg.CTRL, Ctrl.AUTO_CAL | Ctrl.TRIM_DIR)
    await chip.write(Reg.MINLAPS, 0x02)
    await chip.write(Reg.IRQ_EN, Irq.SPREAD | Irq.CAL_DONE)
    await chip.write(Reg.MANUAL, 0x01)
    await chip.write(Reg.TRIM_CHOICE_A, 0xA5)
    await chip.write(Reg.TRIM_CHOICE_B, 0x3C)
    assert await chip.read(Reg.CTRL) == [Ctrl.AUTO_CAL | Ctrl.TRIM_DIR] and await chip.read(Reg.MINLAPS) == [0x02]
    assert await chip.read(Reg.IRQ_EN) == [Irq.SPREAD | Irq.CAL_DONE]
    assert await chip.read(Reg.TRIM_STEP, 4) == [0x00, 0xA5, 0x3C, 0x01]
    assert await chip.read(Reg.SPREAD) == [0x00]
    await chip.write(Reg.MANUAL, 0x00)
    await chip.write(Reg.TRIM_CHOICE_A, 0xFF)      # Only in manual mode
    assert await chip.read(Reg.TRIM_CHOICE_A) == [0xA5]


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def inhibit_and_reset(dut):
    chip = Chip(dut)
    await chip.start(Racer(offset_ps=0.0, noise_ps=0.0))      # Never stops by itself
    await chip.write(Reg.CTRL, Mode.RUN)
    await Timer(3, "us")
    dut.ui_in.value = INHIBIT
    await Timer(1, "us")
    for _ in range(50):
        await Timer(200, "ns")
        assert chip.stopped()
    assert await chip.read(Reg.CTRL) == [Mode.RUN]      # I2C works meanwhile
    dut.ui_in.value = 0
    await Timer(1, "us")
    # Reset without a clock, in the middle of a race and of an ACK
    chip.host.checks = False
    await chip.host.start()
    for i in range(7, -1, -1):
        await chip.host.bit(0x50 >> i & 1)
    await Timer(700, "ns")
    assert dut.sda_low.value == 1
    while chip.stopped():
        await Timer(100, "ns")
    chip.clock.cancel()
    await Timer(100, "ns")
    assert not chip.stopped()
    dut.rst_n.value = 0
    await Timer(5, "ns")
    assert chip.stopped() and dut.uio_oe.value == 0
    dut.rst_n.value = 1
    await Timer(5, "us")
    assert chip.stopped() and dut.uio_oe.value == 0
