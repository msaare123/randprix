# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""What docs/datasheet.md promises."""
from pathlib import Path

import cocotb
from cocotb.triggers import Timer
from cocotb.utils import get_sim_time

from chip import ALARM_PIN, GATES, INHIBIT, IRQ_G, IRQ_P, Chip, CryptoBus, irq_pins, irq_wait, quick_racer
from model.ascon import encrypt, run
from paddock_host import (ID_VALUE as PADDOCK_ID, ACTIVE, CAN_READ, CAN_WRITE, DATA, DEC, DERIVE, ENC, END,
                          ID, KEY_RANDOM, SLOT, STOP, TAG_OK, Paddock, full)
from trng_regs import ID_VALUE, IRQ_EN_RESET, TMAX_RESET, Ctrl, Irq, Mode, Reg, Status, usable


def datasheet_vector():
    lines = (Path(__file__).parents[2] / "docs/datasheet.md").read_text().splitlines()
    return [bytes.fromhex(next(v for v in lines if v.startswith(name + "  ")).removeprefix(name).split()[0])
            for name in ("Key", "Nonce", "Associated data", "Plaintext", "Ciphertext", "Tag")]


@cocotb.test(timeout_time=60, timeout_unit="ms")
@cocotb.parametrize(address=[1, 3])
async def ds_vector(dut, address):
    """7.10 and 5.1: the test vector, at the addresses that no other test uses."""
    key, nonce, ad, text, sealed, tag = datasheet_vector()
    chip = Chip(dut)
    await chip.start(address=address)
    crypto = Paddock(CryptoBus(chip))
    assert await crypto.key(key)
    assert await crypto.decrypt(nonce, ad, sealed + tag) == text
    assert await crypto.status() == full(0) | TAG_OK
    assert await crypto.decrypt(nonce, ad, sealed + bytes([tag[0] ^ 1]) + tag[1:]) is None
    assert await crypto.status() == full(0)


@cocotb.test(timeout_time=60, timeout_unit="ms")
async def ds_reset_erases(dut):
    """3 and 7.5: a reset in the middle of a DEC erases keys and settings."""
    chip = Chip(dut)
    await chip.start()
    bus = CryptoBus(chip)
    crypto = Paddock(bus, irq_wait(dut))
    key, ad, text, nonce = bytes(range(16)), b"box", b"pit stop", bytes(range(16, 32))
    assert await crypto.key(key) and await crypto.key(key, 1, parent=True)
    await chip.write(Reg.TMAX, 99)
    await chip.write(Reg.MINLAPS, 2)
    await chip.write(Reg.IRQ_EN, 0x0F)
    await crypto.start(DEC)
    await crypto.until(CAN_WRITE)
    await bus.write(DATA, nonce)
    await crypto.until(CAN_WRITE)
    await Timer(2, "us")
    assert irq_pins(dut) == IRQ_P
    # The reset comes while the chip gives the ACK for its address
    chip.host.checks = False
    await chip.host.start()
    for i in range(7, -1, -1):
        await chip.host.bit(bus.address << 1 >> i & 1)
    await Timer(700, "ns")
    assert dut.sda_low.value == 1
    dut.rst_n.value = 0
    await Timer(5, "ns")
    assert dut.uio_oe.value == 0 and dut.uo_out.value == 1 << ALARM_PIN
    await Timer(200, "ns")
    if not GATES:               # STATUS alone cannot show that the bits are gone
        for slot in dut.user_project.paddock_inst.g_slot:
            assert slot.slot_inst.bits.value == 0
    dut.rst_n.value = 1
    await Timer(1, "us")
    await chip.host.recover()
    chip.host.checks = True
    await Timer(5, "us")
    assert dut.uio_oe.value == 0
    crypto.irq = None
    assert await crypto.status() == 0
    n = len(chip.racers)
    assert await chip.read(Reg.CTRL, 2) == [Mode.IDLE, Status.ALARM]
    assert await chip.read(Reg.CAL, 11) == [0, (1 << n) - 1, 0, 0, 0, 0, 0, 0, TMAX_RESET, 0, 0]
    assert await chip.read(Reg.LOCK) == [0] and await chip.read(Reg.IRQ, 2) == [0, IRQ_EN_RESET]
    for command in (ENC, DEC, ENC | SLOT, DEC | SLOT, DERIVE, DERIVE | SLOT):
        await crypto.command(command)
        assert await crypto.status() == 0
    key = bytes(range(50, 66))
    assert await crypto.key(key)
    assert await crypto.decrypt(nonce, ad, run(encrypt(key, nonce, ad, text))) == text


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
    assert irq_pins(dut) == 0

    ring = chip.racers[-1]
    good = ring.noise_ps.value, ring.miss_laps.value
    ring.noise_ps.value = ring.miss_laps.value = 0.0
    await irq_wait(dut, IRQ_G)()
    ring.noise_ps.value, ring.miss_laps.value = good
    alone = everything == 1
    flags = (await chip.read(Reg.IRQ))[0]
    assert flags & ~int(Irq.CAL_DONE) == (Irq.RACER | Irq.ALARM if alone else Irq.RACER), flags
    assert await chip.read(Reg.FAIL) == [everything + 1 >> 1]
    assert (await chip.read(Reg.CAL))[0] == everything + 1 >> 1      # Without a write to CAL
    assert dut.uo_out.value[ALARM_PIN] == alone
    await chip.write(Reg.IRQ, 0x0F)
    assert irq_pins(dut) == 0
    while (await chip.read(Reg.CAL))[0]:
        await Timer(20, "us")
    assert await chip.read(Reg.FAIL) == [0] and dut.uo_out.value[ALARM_PIN] == 0
    assert await chip.read(Reg.IRQ) == [Irq.CAL_DONE] and irq_pins(dut) == 0
    assert (await chip.read(Reg.STATUS))[0] & ~int(Status.VALID) == usable(everything)
    await Timer(50, "us")
    assert len(set(await chip.read(Reg.DATA, 16))) > 8


@cocotb.test(timeout_time=60, timeout_unit="ms")
async def ds_bits_once(dut):
    """2: each random bit goes to one device only. Every byte of a nonce and of DATA is
    found in the races of the ring, and no race is in both. DATA is read while Paddock
    collects, so the newest bits at that time are not for DATA."""
    chip, log = Chip(dut), []
    await chip.start(quick_racer(5))      # 8 bits take as long as a short read
    bus = CryptoBus(chip)
    crypto = Paddock(bus)
    assert await crypto.key(bytes(16))
    await chip.write(Reg.ENABLE, 0x01)
    await chip.write(Reg.CTRL, Mode.RUN)
    await chip.write(Reg.CAL, 0x01)
    while (await chip.read(Reg.CAL))[0]:
        await Timer(50, "us")
    cocotb.start_soon(chip.results(0, log))
    await Timer(100, "us")
    await crypto.command(ENC)
    await bus.write(DATA & 3, b"")              # Only the pointers, which then stay
    await chip.write(Reg.DATA)
    seen = []                                   # (device, races so far, before and after, byte)
    for _ in range(16):
        await Timer(130, "us")                  # Both devices have a byte
        for name, address in (("nonce", bus.address), ("data", chip.address)):
            before = len(log)
            byte = (await chip.host.read(address, 1))[0]
            seen.append((name, before, len(log), byte))
    assert not (await chip.read(Reg.STATUS))[0] & Status.UNDERFLOW
    check_bits_once(log, seen)


def check_bits_once(log, seen):
    bits = [r >> 1 & 1 for r in log]
    assert all(r < 1 << 15 for r in log), "a timeout"
    used, start = {}, 0
    # Paddock takes the next 8 bits as soon as its byte is read, the first one lowest
    reads = [s for s in seen if s[0] == "nonce"]
    for (_, first, last, _), (*_, byte) in zip(reads, reads[1:]):
        found = [i for i in range(max(start, first - 1), last + 2)
                 if sum(b << n for n, b in enumerate(bits[i:i + 8])) == byte]
        assert found, f"nonce byte {byte:02x} is not in races {first} to {last}"
        used[first] = found
        start = found[0] + 8
    # DATA has the 8 newest of the others, the first one on top
    for name, first, last, byte in seen[2:-2]:     # The first nonce byte was not looked for
        if name == "nonce":
            taken = [set(range(i, i + 8)) for i in used[first]]
            continue
        found = False
        for others in taken:
            for end in range(first - 1, last + 2):
                free = [i for i in range(end) if i not in others][-8:]
                found |= sum(bits[i] << 7 - n for n, i in enumerate(free)) == byte
        assert found, f"DATA {byte:02x} at races {first} to {last}"


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def ds_mode_change(dut):
    """7.4 and 7.9: healthy racers, but not in RUN. Paddock waits, and uses no raw bit."""
    chip = Chip(dut)
    await chip.start(quick_racer())
    crypto = Paddock(CryptoBus(chip))
    key = bytes(range(16))
    assert await crypto.key(key)
    await chip.calibrate()
    for ring in chip.racers:                    # Fewer laps to simulate from here on
        for name in ("offset_ps", "noise_ps", "lap_ps", "close_ps"):
            getattr(ring, name).value = 5 * getattr(ring, name).value
    # A nonce byte needs only 8 bits, and none comes
    for mode in (Mode.IDLE, Mode.RAW, Mode.LAP):
        await chip.write(Reg.CTRL, mode)
        await crypto.command(ENC)
        if mode:
            await Timer(100, "us")
            await chip.read(Reg.DATA, 20)      # Or the racer would wait for the host
        await Timer(300, "us")
        assert await crypto.status() == ACTIVE | full(0)
        await crypto.command(STOP)
        assert await crypto.idle() == full(0)
    await chip.write(Reg.CTRL, Mode.RUN)
    await Timer(100, "us")
    await crypto.command(KEY_RANDOM | SLOT)
    await Timer(300, "us")
    await chip.write(Reg.CTRL, Mode.RAW)
    await Timer(100, "us")
    began = get_sim_time("ms")
    while get_sim_time("ms") - began < 15:      # Enough for a whole key
        await chip.read(Reg.DATA, 32)
    assert await crypto.status() == ACTIVE | full(0)
    await chip.write(Reg.CTRL, Mode.RUN)
    dut.ui_in.value = INHIBIT
    await Timer(300, "us")
    assert await crypto.status() == ACTIVE | full(0)
    dut.ui_in.value = 0
    assert await crypto.idle() == full(0) | full(1)
    assert dut.uo_out.value[ALARM_PIN] == 0


@cocotb.test(timeout_time=60, timeout_unit="ms")
async def ds_shared_irq(dut):
    """3 and 7.8: both IRQ pins on one wire. A racer fails during a DEC."""
    chip = Chip(dut)
    await chip.start(quick_racer())
    await chip.calibrate()
    await chip.write(Reg.IRQ, 0x0F)
    bus = CryptoBus(chip)
    crypto = Paddock(bus, irq_wait(dut, IRQ_G | IRQ_P))
    key, nonce, ad, text = bytes(range(16)), bytes(range(16, 32)), b"box", b"pit stop"
    sealed = run(encrypt(key, nonce, ad, text))
    assert await crypto.key(key) and irq_pins(dut) == 0

    await crypto.start(DEC)
    await crypto.until(CAN_WRITE)
    await bus.write(DATA, nonce)
    ring = chip.racers[-1]
    ring.noise_ps.value = ring.miss_laps.value = 0.0
    await irq_wait(dut, IRQ_G)()
    await crypto.until(CAN_WRITE)               # The wire is low, but not only for Paddock
    await Timer(2, "us")
    assert irq_pins(dut) == IRQ_G | IRQ_P
    flags = (await chip.read(Reg.IRQ))[0]
    assert flags == (Irq.RACER | Irq.ALARM if len(chip.racers) == 1 else Irq.RACER)
    await chip.write(Reg.IRQ, flags)
    assert irq_pins(dut) == IRQ_P               # Still low, for the other device
    await crypto.ad(ad)
    assert await crypto.text(sealed[:-16]) == text
    await crypto.until(CAN_WRITE)
    await bus.write(DATA, sealed[-16:])
    await crypto.irq()
    assert irq_pins(dut) == IRQ_P
    assert await crypto.status() == full(0) | TAG_OK
    await Timer(5, "us")
    assert irq_pins(dut) == 0


@cocotb.test(timeout_time=60, timeout_unit="ms")
async def ds_interleaved(dut):
    """5.2: at 100 kHz, the generator is read after every transfer of a DEC. Each device
    keeps its own pointer: that of the generator goes up by one, that of Paddock stays."""
    chip = Chip(dut)
    await chip.start(khz=100)
    settings = {Reg.TMAX: 99, Reg.MINLAPS: 2, Reg.ID: ID_VALUE, Reg.CONFIG: 0x08 | len(chip.racers),
                Reg.IRQ_EN: Irq.SPREAD | Irq.CAL_DONE}
    for register in (Reg.TMAX, Reg.MINLAPS, Reg.IRQ_EN):
        await chip.write(register, settings[register])
    pointer = Reg.TMAX
    await chip.write(pointer)

    class Between(CryptoBus):
        async def other(self):
            nonlocal pointer
            assert await chip.host.read(chip.address, 1) == [settings.get(pointer, 0)], hex(pointer)
            pointer += 1
            if pointer > Reg.IRQ_EN:
                pointer = Reg.TMAX
                await chip.write(pointer)

        async def write(self, register, data):
            await super().write(register, data)
            await self.other()

        async def read(self, register, n):
            data = await super().read(register, n)
            await self.other()
            return data

    bus = Between(chip)
    crypto = Paddock(bus)
    key, nonce, ad, text = bytes(range(16)), bytes(range(16, 32)), b"box", b"seventeen letters"
    assert await crypto.key(key)
    assert await crypto.decrypt(nonce, ad, run(encrypt(key, nonce, ad, text))) == text
    assert await bus.read(ID, 1) == [PADDOCK_ID]
    for _ in range(3):
        await bus.other()
        assert await chip.host.read(bus.address, 1) == [PADDOCK_ID]


@cocotb.test(timeout_time=60, timeout_unit="ms")
async def ds_timing(dut):
    """4.3: the waits of Paddock, from a STOP until IRQ_P."""
    chip = Chip(dut)
    await chip.start()
    bus = CryptoBus(chip)
    crypto = Paddock(bus, irq_wait(dut))
    clocks = {}

    async def measure(name, transfer):
        await transfer
        began = get_sim_time("ns") - chip.host.low      # The host waits that long after its STOP
        await crypto.irq()
        clocks[name] = (get_sim_time("ns") - began) / 20

    key, nonce, text = bytes(range(16)), bytes(range(16, 32)), bytes(range(32))
    sealed = run(encrypt(key, nonce, text, text))
    assert await crypto.key(key) and await crypto.key(key, 1, parent=True)
    await crypto.start(DEC)
    await crypto.until(CAN_WRITE)
    await measure("start", bus.write(DATA, nonce))
    await crypto.until(CAN_WRITE)
    await measure("data block", bus.write(DATA, text[:16]))
    await crypto.until(CAN_WRITE)
    await measure("last data block", bus.write(DATA, text[16:]))
    await crypto.until(CAN_WRITE)
    await crypto.command(END)
    await crypto.until(CAN_READ)
    await bus.read(DATA, 16)
    await crypto.until(CAN_WRITE)
    await measure("text block", bus.write(DATA, sealed[:16]))
    await crypto.until(CAN_READ)
    await bus.read(DATA, 16)
    await crypto.until(CAN_WRITE)
    await measure("last text block", bus.write(DATA, sealed[16:32]))
    await crypto.until(CAN_WRITE)
    await measure("end", crypto.command(END))
    await crypto.until(CAN_WRITE)
    await bus.write(DATA, sealed[32:])
    assert await crypto.idle() & TAG_OK
    await measure("derive, first part", crypto.start(DERIVE))
    await crypto.until(CAN_WRITE)
    await measure("derive, second part", bus.write(DATA, b"lap00001"))
    assert await crypto.idle() == full(0) | full(1, True)
    clocks["derive"] = clocks.pop("derive, first part") + clocks.pop("derive, second part")
    dut._log.info("clocks: %s", clocks)
    promised = {"start": 24_100, "end": 25_500, "derive": 170_900}
    for name, value in clocks.items():
        assert abs(value / promised.get(name, 15_550) - 1) < 0.02, (name, value)
