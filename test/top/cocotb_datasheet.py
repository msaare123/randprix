# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""What docs/datasheet.md promises."""
import cocotb
from cocotb.triggers import Timer

from chip import ALARM_PIN, Chip, irq_low, quick_racer
from model.lap_timer import lap_ps
from trng_regs import ID_VALUE, IRQ_EN_RESET, TMAX_RESET, Ctrl, Irq, Mode, Reg, Status, select, usable


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def ds_reset_erases(dut):
    """3: a reset in the middle of a transfer erases the settings."""
    chip = Chip(dut)
    await chip.start()
    await chip.write(Reg.TMAX, 99)
    await chip.write(Reg.MINLAPS, 2)
    await chip.write(Reg.IRQ_EN, 0x0F)
    # The reset comes while the chip gives the ACK for its address
    chip.host.checks = False
    await chip.host.start()
    for i in range(7, -1, -1):
        await chip.host.bit(chip.address << 1 >> i & 1)
    await Timer(700, "ns")
    assert dut.sda_low.value == 1
    dut.rst_n.value = 0
    await Timer(5, "ns")
    assert dut.uio_oe.value == 0 and dut.uo_out.value == 1 << ALARM_PIN
    await Timer(200, "ns")
    dut.rst_n.value = 1
    await Timer(1, "us")
    await chip.host.recover()
    chip.host.checks = True
    await Timer(5, "us")
    assert dut.uio_oe.value == 0
    n = len(chip.racers)
    assert await chip.read(Reg.CTRL, 2) == [Mode.IDLE, Status.ALARM]
    assert await chip.read(Reg.CAL, 11) == [0, (1 << n) - 1, 0, 0, 0, 0, 0, 0, TMAX_RESET, 0, 0]
    assert await chip.read(Reg.LOCK) == [0] and await chip.read(Reg.IRQ, 2) == [0, IRQ_EN_RESET]


@cocotb.test(timeout_time=60, timeout_unit="ms")
async def ds_startup_repair(dut):
    """6.7: the start-up table. Then 6.2 and 6.6: a racer fails, and the chip repairs it."""
    chip = Chip(dut)
    await chip.start(quick_racer())
    everything = chip.all_racers
    assert await chip.read(Reg.ID) == [ID_VALUE]
    await chip.write(Reg.LOCK, 0x01)
    while (await chip.read(Reg.CAL))[0] & 0x0F:
        await Timer(20, "us")
    assert (await chip.read(Reg.STATUS))[0] >> 4 == everything
    await chip.write(Reg.CTRL, Mode.RUN)
    for mode in (Mode.RAW, Mode.LAP):
        await chip.write(Reg.CTRL, mode)
        assert await chip.read(Reg.CTRL) == [Ctrl.AUTO_CAL | Mode.RUN]
    await Timer(50, "us")
    assert len(set(await chip.read(Reg.DATA, 16))) > 8
    assert irq_low(dut) == 0

    ring = chip.racers[-1]
    good = ring.noise_ps.value, ring.miss_laps.value
    ring.noise_ps.value = ring.miss_laps.value = 0.0
    while not irq_low(dut):
        await dut.uio_oe.value_change
    ring.noise_ps.value, ring.miss_laps.value = good
    alone = everything == 1
    flags = (await chip.read(Reg.IRQ))[0]
    assert flags & ~int(Irq.CAL_DONE) == (Irq.RACER | Irq.ALARM if alone else Irq.RACER), flags
    assert await chip.read(Reg.FAIL) == [everything + 1 >> 1]
    assert (await chip.read(Reg.CAL))[0] == everything + 1 >> 1      # Without a write to CAL
    assert dut.uo_out.value[ALARM_PIN] == alone
    await chip.write(Reg.IRQ, 0x0F)
    assert irq_low(dut) == 0
    while (await chip.read(Reg.CAL))[0]:
        await Timer(20, "us")
    assert await chip.read(Reg.FAIL) == [0] and dut.uo_out.value[ALARM_PIN] == 0
    assert await chip.read(Reg.IRQ) == [Irq.CAL_DONE] and irq_low(dut) == 0
    assert (await chip.read(Reg.STATUS))[0] & ~int(Status.VALID) == usable(everything)
    await Timer(50, "us")
    assert len(set(await chip.read(Reg.DATA, 16))) > 8


@cocotb.test(timeout_time=60, timeout_unit="ms")
async def ds_seed(dut):
    """6.8 and 6.9: a 256-bit seed at 400 kHz in two reads of 16 bytes, without an empty one.
    The lap time of every racer. Then an alarm, which empties the full buffer."""
    chip = Chip(dut)
    await chip.start(quick_racer())                 # Laps of 1 ns
    await chip.calibrate()
    await chip.read(Reg.STATUS)
    seed = []
    for _ in range(2):
        while (await chip.read(Reg.LEVEL))[0] < 16:
            await Timer(50, "us")
        seed += await chip.read(Reg.DATA, 16)
    assert not (await chip.read(Reg.STATUS))[0] & Status.UNDERFLOW and len(set(seed)) > 20
    for racer in range(len(chip.racers)):
        await chip.write(Reg.CTRL, Mode.RUN | select(racer))
        await Timer(20, "us")
        assert abs(lap_ps((await chip.read(Reg.LAPTIME))[0]) - 1000) < 40
    while (await chip.read(Reg.LEVEL))[0] < 16:
        await Timer(50, "us")
    for ring in chip.racers:
        ring.noise_ps.value = ring.miss_laps.value = 0.0
    while not dut.uo_out.value[ALARM_PIN]:
        await Timer(20, "us")
    await Timer(1, "us")
    assert await chip.read(Reg.LEVEL) == [0] and await chip.read(Reg.DATA, 2) == [0, 0]
