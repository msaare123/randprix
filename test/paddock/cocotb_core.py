# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Paddock behind its byte streams, with the real driver in front of it. The
right answers come from model/ascon.py."""
import random
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer
from cocotb.utils import get_sim_time

from model import paddock
from model.ascon import encrypt, run
from paddock_host import (ACTIVE, CAN_READ, CAN_WRITE, CMD, DATA, DEC, DERIVE, ENC, END, ID, IRQ, KEY_HOST, KEY_RANDOM,
                          PARENT, SLOT, STATUS, STOP, STREAM, TAG_OK, ZERO, Paddock, Stopped, full)


def pack(stream):
    return bytes(sum(bit << i for i, bit in enumerate(stream[n:n + 8])) for n in range(0, len(stream), 8))


class Bus:
    """Bytes as i2c_slave gives them, but a little faster than at 400 kHz."""
    GAP = 18            # us

    def __init__(self, dut, seed=1):
        self.dut, self.rng, self.taken = dut, random.Random(seed), []

    async def start(self, bit_ns=2_000):
        dut = self.dut
        for name in ("rst_n", "active", "s_wr_axis_tdata", "s_wr_axis_tvalid", "m_rd_axis_tready",
                     "s_rand_axis_tdata", "s_rand_axis_tvalid", "alarm"):
            getattr(dut, name).value = 0
        cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
        await Timer(105, "ns")
        dut.rst_n.value = 1
        await RisingEdge(dut.clk)
        cocotb.start_soon(self.random_bits(bit_ns))
        return self

    async def random_bits(self, bit_ns):
        """One clock per bit. Those that are taken are kept for the test."""
        dut = self.dut
        while True:
            await Timer(self.rng.randrange(bit_ns // 2, bit_ns), "ns")
            await RisingEdge(dut.clk)
            if dut.alarm.value:
                continue
            bit = self.rng.getrandbits(1)
            dut.s_rand_axis_tdata.value = bit
            dut.s_rand_axis_tvalid.value = 1
            await FallingEdge(dut.clk)
            if dut.s_rand_axis_tready.value:
                self.taken.append(bit)
            await RisingEdge(dut.clk)
            dut.s_rand_axis_tvalid.value = 0

    async def _begin(self):
        self.dut.active.value = 0
        await Timer(self.GAP, "us")
        await RisingEdge(self.dut.clk)
        self.dut.active.value = 1
        await RisingEdge(self.dut.clk)

    async def _byte(self, value):
        await Timer(self.GAP, "us")
        await RisingEdge(self.dut.clk)
        self.dut.s_wr_axis_tdata.value = value
        self.dut.s_wr_axis_tvalid.value = 1
        await RisingEdge(self.dut.clk)
        self.dut.s_wr_axis_tvalid.value = 0

    async def write(self, register, data):
        await self._begin()
        for value in (register, *data):
            await self._byte(value)
        await RisingEdge(self.dut.clk)
        self.dut.active.value = 0

    async def read(self, register, n):
        await self.write(register, [])
        await self._begin()
        out = []
        for _ in range(n):
            await Timer(self.GAP, "us")
            await RisingEdge(self.dut.clk)
            self.dut.m_rd_axis_tready.value = 1
            await FallingEdge(self.dut.clk)
            out.append(int(self.dut.m_rd_axis_tdata.value))
            await RisingEdge(self.dut.clk)
            self.dut.m_rd_axis_tready.value = 0
        self.dut.active.value = 0
        return out

    def slot(self, i=0):
        return int(self.dut.g_slot[i].slot_inst.bits.value).to_bytes(16, "little")

    def erased(self):
        core = self.dut.ascon_inst.perm_inst
        return not any(int(r.bits.value) or int(r.spare.value)
                       for r in [*(core.g_row[i].row_inst for i in range(5)), *(core.g_line[i].line_inst for i in range(2))])


KEY = bytes(range(0x30, 0x40))
FULL = full(0)


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def wrong_lengths(dut):
    """The driver refuses them, where the chip would wait or cut a key."""
    bus = await Bus(dut).start()
    chip = Paddock(bus)
    for call in (chip.key(KEY[:15]), chip.key(KEY + b"1"), chip.derive(b"1234567"), chip.derive(b"123456789")):
        try:
            await call
        except ValueError:
            continue
        assert False, "accepted"
    assert await chip.key(KEY)
    for nonce, sealed in ((bytes(15), bytes(16)), (bytes(17), bytes(16)), (bytes(16), bytes(15))):
        assert await chip.decrypt(nonce, b"", sealed) is None
    assert await chip.decrypt(bytes(16), b"", run(encrypt(KEY, bytes(16), b"", b""))) == b""


@cocotb.test(timeout_time=100, timeout_unit="ms")
@cocotb.parametrize(lengths=[(0, 0), (3, 16), (16, 5), (17, 33)])
async def host_key(dut, lengths):
    """There and back with a key from the host, against the model."""
    bus = await Bus(dut, sum(lengths)).start()
    chip = Paddock(bus)
    assert await bus.read(ID, 1) == [0xE8] and await chip.status() == 0
    assert await chip.key(KEY) and bus.slot() == KEY
    assert dut.ctrl_inst.byte_reg.value == 0        # No copy of its last byte
    ad, text = map(bus.rng.randbytes, lengths)
    nonce, sealed = await chip.encrypt(ad, text)
    assert nonce == pack(bus.taken) and len(bus.taken) == 128
    assert sealed == run(encrypt(KEY, nonce, ad, text))
    assert await chip.idle() == FULL and bus.slot() == KEY and bus.erased()
    assert await chip.decrypt(nonce, ad, sealed) == text
    assert await chip.status() == FULL | TAG_OK
    await chip.command(DEC | SLOT)                  # Refused, so the old result does not count
    assert await chip.status() == FULL
    assert await chip.decrypt(nonce, ad, sealed) == text
    assert await chip.status() == FULL | TAG_OK
    wrong = bytearray(sealed)
    wrong[bus.rng.randrange(len(wrong))] ^= 1 << bus.rng.randrange(8)
    assert await chip.decrypt(nonce, ad, wrong) is None
    assert len(bus.taken) == 128 and bus.slot() == KEY and bus.erased()


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def random_key(dut):
    """The key is the XOF of 512 bits that nobody else gets. Nothing shows it."""
    bus = await Bus(dut).start()
    chip = Paddock(bus)
    seen = []

    async def spy():
        """Reads DATA in secret, without taking the byte."""
        while len(seen) < 1000:
            await Timer(5, "us")
            await RisingEdge(dut.clk)
            seen.append(dut.ctrl_inst.can_read.value or dut.ascon_inst.m_data_valid.value)

    cocotb.start_soon(spy())
    assert await chip.key()
    assert len(bus.taken) == 512 and not any(seen) and len(seen) == 1000
    key = paddock.random_key(pack(bus.taken))
    assert bus.slot() == key and bus.erased() and int(dut.ctrl_inst.byte_reg.value) == 0
    nonce, sealed = await chip.encrypt(b"", b"lap")
    assert sealed == run(encrypt(key, nonce, b"", b"lap"))
    await chip.command(ZERO)
    assert await chip.idle() == 0 and not any(bus.slot())


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def no_key_no_operation(dut):
    bus = await Bus(dut).start()
    chip = Paddock(bus)
    for code in (ENC, DEC, END, STOP, DERIVE, DERIVE | SLOT):
        await chip.command(code)
        assert await chip.status() == 0
    # A key that is not complete is no key, also if there was one before
    assert await chip.key(KEY)
    await chip.command(KEY_HOST | PARENT)
    await bus.write(DATA, [1, 2, 3])
    assert await chip.status() == ACTIVE | CAN_WRITE
    await chip.command(STOP)
    assert await chip.idle() == 0
    await chip.command(ENC)
    assert await chip.status() == 0
    assert not any(await bus.read(DATA, 3))


@cocotb.test(timeout_time=100, timeout_unit="ms")
@cocotb.parametrize(what=["start", "write", "read", "end", "stop", "second byte"])
async def misuse_stops(dut, what):
    """Whatever does not fit ends the operation, and the slot survives."""
    bus = await Bus(dut).start()
    chip = Paddock(bus)
    assert await chip.key(KEY)
    await chip.command(DEC)
    await chip.until(CAN_WRITE)
    await bus.write(DATA, bytes(16))
    assert await chip.status() == ACTIVE | FULL
    if what == "start":
        await chip.command(ENC)
    elif what == "write":
        await bus.write(DATA, [1])
    elif what == "read":
        assert await bus.read(DATA, 1) == [0]
    elif what == "end":
        await chip.command(END)
    elif what == "stop":
        await chip.command(STOP)
    else:                               # Too much for a block, into the pause
        await chip.until(CAN_WRITE)
        await bus.write(DATA, bytes(17))
    assert await chip.idle() == FULL and bus.slot() == KEY and bus.erased()
    try:
        await chip.ad(b"x")
    except Stopped:
        pass
    else:
        raise AssertionError("went on after a stop")
    nonce, sealed = await chip.encrypt(b"", b"")
    assert sealed == run(encrypt(KEY, nonce, b"", b""))


@cocotb.test(timeout_time=100, timeout_unit="ms")
@cocotb.parametrize(after_us=[300, 5_100, 5_500])
async def alarm_stops_a_key(dut, after_us):
    """While bits come in, in the last permutations, and an alarm that stays."""
    bus = await Bus(dut).start()
    chip = Paddock(bus)
    assert await chip.key(KEY)
    await chip.command(KEY_RANDOM)
    await Timer(after_us, "us")
    assert await chip.status() & ACTIVE
    dut.alarm.value = 1
    assert await chip.idle() == 0 and bus.erased()
    await chip.command(KEY_RANDOM)
    assert await chip.idle() == 0
    # The host can still use a key of its own, but there are no nonces
    assert await chip.key(KEY)
    await chip.command(ENC)
    assert await chip.idle() == FULL and bus.slot() == KEY
    sealed = run(encrypt(KEY, bytes(16), b"", b"box"))
    assert await chip.decrypt(bytes(16), b"", sealed) == b"box"


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def alarm_in_the_last_clock(dut):
    """The key is complete, and the slot becomes full at the next clock edge."""
    bus = await Bus(dut).start()
    chip = Paddock(bus)
    ctrl = dut.ctrl_inst
    await chip.command(KEY_RANDOM)
    while int(ctrl.turn_reg.value) != 12:
        await ctrl.turn_reg.value_change
    await FallingEdge(dut.clk)
    assert ctrl.key_done.value and dut.stop_ready.value and not ctrl.stop_reg.value
    dut.alarm.value = 1
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.alarm.value = 0
    assert await chip.idle() == 0 and bus.erased()


@cocotb.test(timeout_time=100, timeout_unit="ms")
@cocotb.parametrize(slot=[0, 1], parent=[False, True])
async def derived_key(dut, slot, parent):
    """From the parent key in the other slot, which stays. Nothing shows a key."""
    bus = await Bus(dut, 7).start()
    chip = Paddock(bus)
    assert await chip.key(KEY, 1 - slot, parent=True)
    seen = [0]

    async def spy():
        while True:
            await Timer(3, "us")
            await RisingEdge(dut.clk)
            seen[0] |= int(dut.ctrl_inst.can_read.value) | int(dut.ascon_inst.m_data_valid.value)

    task = cocotb.start_soon(spy())
    ident = bus.rng.randbytes(8)
    assert await chip.derive(ident, slot, parent)
    task.cancel()
    key = paddock.derived_key(KEY, parent, ident)
    assert bus.slot(slot) == key and bus.slot(1 - slot) == KEY
    assert not seen[0] and not bus.taken and bus.erased()
    if not parent:
        nonce, sealed = await chip.encrypt(b"", b"lap", slot)
        assert sealed == run(encrypt(key, nonce, b"", b"lap"))
        assert await chip.decrypt(nonce, b"", sealed, slot) == b"lap"
    assert await chip.status() & ~TAG_OK == full(slot, parent) | full(1 - slot, True)


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def key_types(dut):
    """What a key is not for does not start, and changes nothing."""
    bus = await Bus(dut).start()
    chip = Paddock(bus)
    other = bytes(16 * [0xA5])
    assert await chip.key(KEY, 0, parent=True) and await chip.key(other, 1)
    state = full(0, True) | full(1)

    async def refused(*commands):
        for command in commands:
            await chip.command(command)
            assert await chip.status() == state, command
        assert bus.slot(0) == KEY and bus.slot(1) == other

    # A parent key in 0: no messages, no refill. A data key in 1: no parent
    await refused(ENC, DEC, KEY_HOST, KEY_RANDOM, KEY_HOST | PARENT, DERIVE, DERIVE | PARENT)
    # A data key may be replaced, and parents in both slots protect each other
    other = bytes(16 * [0x5A])
    assert await chip.key(other, 1, parent=True)
    state = full(0, True) | full(1, True)
    await refused(ENC | SLOT, DEC | SLOT, KEY_HOST | SLOT, DERIVE, DERIVE | SLOT)
    # ZERO erases key and type together, and only one slot
    await chip.command(ZERO | PARENT)
    assert await chip.idle() == full(1, True) and not any(bus.slot(0)) and bus.slot(1) == other
    assert await chip.key(KEY, 0)
    state = full(0) | full(1, True)
    await refused(DERIVE | SLOT)


@cocotb.test(timeout_time=100, timeout_unit="ms")
@cocotb.parametrize(turn=[4, 5, 6, 7, 8, 10, 11], inside=[True, False])
async def stop_in_derive(dut, turn, inside):
    """Inside each turn, and in the permutation before it. The parent key turns in
    6 and 7, and must go on until it is back in its place. The new slot is empty."""
    bus = await Bus(dut).start()
    chip = Paddock(bus)
    assert await chip.key(KEY, 0, parent=True)
    await chip.command(DERIVE | SLOT)

    async def ident():
        await chip.until(CAN_WRITE)
        await bus.write(DATA, bytes(8))

    task = cocotb.start_soon(ident())
    ctrl = dut.ctrl_inst
    while not (int(ctrl.turn_reg.value) == turn and bool(dut.busy.value) != inside):
        await Timer(1, "us")
        if turn == 4 and not inside:
            break                       # Nothing comes before the first turn
    await RisingEdge(dut.clk)
    task.cancel()
    dut.s_wr_axis_tvalid.value = dut.m_rd_axis_tready.value = 0
    if inside and turn in (6, 7):
        assert bus.slot(0) != KEY
    bus.GAP = 0.1                       # Before the turn ends
    await chip.command(STOP)
    assert int(ctrl.turn_reg.value) == turn or turn == 4
    bus.GAP = Bus.GAP
    assert await chip.idle() == full(0, True)
    assert bus.slot(0) == KEY and bus.erased()
    assert await chip.derive(b"12345678")
    assert bus.slot(1) == paddock.derived_key(KEY, False, b"12345678")


def irq_pin(dut):
    """Waits for the pin like a host. Afterwards `waits` is the number of times."""
    async def wait():
        wait.waits += 1
        await Timer(1, "us")
        while not dut.irq_low.value:
            await RisingEdge(dut.irq_low)
    wait.waits = 0
    return wait


@cocotb.test(timeout_time=200, timeout_unit="ms")
@cocotb.parametrize(what=["random_key", "derive", "message", "stream"])
async def irq_replaces_polling(dut, what):
    """The driver waits only for the pin, and each time one read of STATUS shows
    what it waited for. The pin is never low for nothing or during a transfer."""
    bus = await Bus(dut, 3).start()
    irq = irq_pin(dut)
    chip = Paddock(bus, irq)
    wrong, reads = [], [0]
    status = chip.status

    async def counted():
        reads[0] += 1
        return await status()

    async def watch():
        ctrl, reason = dut.ctrl_inst, False
        while True:
            await RisingEdge(dut.clk)
            if dut.irq_low.value and not reason:
                wrong.append(cocotb.utils.get_sim_time("us"))
            reason = not dut.active.value and bool(
                ctrl.can_read.value or ctrl.can_write.value or ctrl.idle.value)

    chip.status = counted
    task = cocotb.start_soon(watch())
    if what == "random_key":
        assert await chip.key()
    elif what == "stream":
        assert len(set(await chip.random(40))) > 20
    else:
        assert await chip.key(KEY, 0, parent=what == "derive")
    if what == "derive":
        assert await chip.derive(b"12345678")
    if what == "message":
        nonce, sealed = await chip.encrypt(b"a", b"seventeen letters")
        assert sealed == run(encrypt(KEY, nonce, b"a", b"seventeen letters"))
        assert await chip.decrypt(nonce, b"a", sealed) == b"seventeen letters"
    assert reads[0] == irq.waits > 0
    await Timer(5, "us")
    assert not dut.irq_low.value and not wrong
    task.cancel()


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def irq_at_the_end(dut):
    """Each way in which an operation ends pulls the pin, until STATUS is read."""
    bus = await Bus(dut).start()
    chip = Paddock(bus, irq_pin(dut))

    async def released_by_status_only():
        await chip.irq()
        assert await bus.read(ID, 1) == [0xE8]
        await Timer(5, "us")
        assert dut.irq_low.value
        assert not await chip.status() & ACTIVE
        await Timer(5, "us")
        assert not dut.irq_low.value

    await chip.start(ENC)                       # Refused, there is no key
    await released_by_status_only()
    await chip.start(ZERO)
    await released_by_status_only()
    await chip.start(KEY_HOST)
    await chip.command(STOP)
    await released_by_status_only()
    await chip.start(KEY_HOST)
    await chip.until(CAN_WRITE)
    await chip.command(END)                     # Misuse
    await released_by_status_only()
    await chip.start(KEY_RANDOM)
    await Timer(300, "us")
    dut.alarm.value = 1
    await released_by_status_only()
    dut.alarm.value = 0
    # The next start decides again: without its bit the pin stays quiet
    await chip.start(ZERO)
    await chip.irq()
    await chip.command(KEY_HOST)
    for _ in range(100):
        await Timer(5, "us")
        assert not dut.irq_low.value
    assert await chip.status() & CAN_WRITE


@cocotb.test(timeout_time=100, timeout_unit="ms")
@cocotb.parametrize(slot=[0, 1], parent=[False, True])
async def random_key_everywhere(dut, slot, parent):
    """Into each slot and as each type, and the other slot stays as it is."""
    bus = await Bus(dut, 5).start()
    chip = Paddock(bus)
    assert await chip.key(KEY, 1 - slot)
    assert await chip.key(None, slot, parent)
    assert bus.slot(slot) == paddock.random_key(pack(bus.taken)) and bus.slot(1 - slot) == KEY
    assert await chip.status() == full(slot, parent) | full(1 - slot)


PARENT_KEY = bytes(range(0x50, 0x60))
BOTH = full(0) | full(1, True)


async def two_keys(dut, seed=1):
    """A data key in slot 0 and a parent key in slot 1."""
    bus = await Bus(dut, seed).start()
    chip = Paddock(bus)
    assert await chip.key(KEY) and await chip.key(PARENT_KEY, 1, parent=True)
    return bus, chip


async def keys_still_work(bus, chip):
    """Also that the next key goes into its slot, not to the host."""
    assert await chip.idle() == BOTH and bus.slot(0) == KEY and bus.slot(1) == PARENT_KEY
    assert bus.erased() and int(bus.dut.ctrl_inst.byte_reg.value) == 0
    assert not any(await bus.read(DATA, 2))
    await chip.command(DERIVE)
    while (status := await chip.status()) & ACTIVE:
        assert not status & CAN_READ
        if status & CAN_WRITE:
            await bus.write(DATA, b"12345678")
    assert bus.slot(0) == paddock.derived_key(PARENT_KEY, False, b"12345678")
    assert bus.slot(1) == PARENT_KEY


@cocotb.test(timeout_time=200, timeout_unit="ms")
@cocotb.parametrize(slow=[False, True])
async def stream(dut, slow):
    """Each 32 bytes are the XOF of 640 bits of their own. No slot ever moves, and a
    host that comes late gets the same bytes."""
    bus, chip = await two_keys(dut)
    await chip.command(KEY_RANDOM | STREAM | SLOT | PARENT)     # The slot does not matter
    out = []
    while len(out) < 72:
        await chip.until(CAN_READ)
        if slow and len(out) % 32 in (0, 24):
            await Timer(4, "ms")
            assert await chip.status() == ACTIVE | CAN_READ | BOTH
        out += await bus.read(DATA, 7 if slow and len(out) % 8 == 0 else 1 if slow else 8)
        assert bus.slot(0) == KEY and bus.slot(1) == PARENT_KEY
    fresh = [pack(bus.taken[i:i + 640]) for i in (0, 640, 1280)]
    assert bytes(out) == b"".join(map(paddock.random_block, fresh))[:72]
    await chip.command(STOP)
    await keys_still_work(bus, chip)


@cocotb.test(timeout_time=200, timeout_unit="ms")
@cocotb.parametrize(when=["bits", "permutation", "output", "erase", "restart", "last byte"],
                    how=["stop", "alarm"])
async def stream_ends(dut, when, how):
    """Any time. What was not read is gone, and the slots stay."""
    await end_stream(dut, when, how)


@cocotb.test(timeout_time=200, timeout_unit="ms")
@cocotb.parametrize(how=["start", "write", "end", "read"])
async def stream_misuse(dut, how):
    """All of them stop the core in the same way, so one moment is enough."""
    await end_stream(dut, "output", how)


async def end_stream(dut, when, how):
    bus, chip = await two_keys(dut, 4)
    ctrl, ascon = dut.ctrl_inst, dut.ascon_inst
    await chip.command(KEY_RANDOM | STREAM)
    if when == "bits":
        await Timer(300, "us")
    elif when == "permutation":
        while int(ctrl.turn_reg.value) != 10:
            await Timer(5, "us")
        assert dut.busy.value
    else:
        for _ in range(3):
            await chip.until(CAN_READ)
            await bus.read(DATA, 8)
        await chip.until(CAN_READ)
        if when != "output":
            await bus.read(DATA, 7)
        if when in ("erase", "restart"):
            # The commands below arrive while the core erases, or right after it
            bus.GAP = 0.1
            while int(ascon.state_reg.value) != 10:
                await Timer(1, "us")
            if when == "restart":
                while int(ascon.state_reg.value) != 1:
                    await RisingEdge(dut.clk)
    if how == "read":
        await bus.read(DATA, 9)
    elif how == "alarm":
        bus.GAP = Bus.GAP
        dut.alarm.value = 1
    elif how == "write":
        await bus.write(DATA, [1])
    else:
        await chip.command({"stop": STOP, "start": ENC, "end": END}[how])
    bus.GAP = Bus.GAP
    assert await chip.idle() == BOTH
    dut.alarm.value = 0
    await Timer(2, "ms")                    # It does not start again by itself
    await keys_still_work(bus, chip)


@cocotb.test(timeout_time=100, timeout_unit="ms")
@cocotb.parametrize(clocks=range(8))
async def stream_stop_at_the_restart(dut, clocks):
    """STOP in each clock around the one where the core is idle between two blocks,
    while the last byte still waits for the host."""
    bus, chip = await two_keys(dut)
    ascon = dut.ascon_inst
    await chip.command(KEY_RANDOM | STREAM)
    for count in (8, 8, 8, 7):
        await chip.until(CAN_READ)
        await bus.read(DATA, count)
    await bus.write(CMD, [])                        # Only the pointer
    dut.active.value = 1
    dut.s_wr_axis_tdata.value = CMD
    dut.s_wr_axis_tvalid.value = 1
    await RisingEdge(dut.clk)
    dut.s_wr_axis_tdata.value = STOP
    dut.s_wr_axis_tvalid.value = 0
    while not (int(ascon.state_reg.value) == 10 and int(ascon.row_reg.value) == 5 and int(ascon.index.value) == 63):
        await RisingEdge(dut.clk)
    for _ in range(clocks + 1):
        await RisingEdge(dut.clk)
    dut.s_wr_axis_tvalid.value = 1
    await RisingEdge(dut.clk)
    dut.s_wr_axis_tvalid.value = 0
    dut.active.value = 0
    await keys_still_work(bus, chip)


@cocotb.test(timeout_time=100, timeout_unit="ms")
@cocotb.parametrize(count=[16, 32])
async def stream_alarm_in_the_last_read(dut, count):
    """The rest of that read is 0x00, and the driver must not take it for random."""
    bus = await Bus(dut).start()
    chip = Paddock(bus)
    read, left = bus.read, [count]

    async def alarm():
        await Timer(4 * bus.GAP, "us")
        dut.alarm.value = 1

    async def last_read_fails(register, n):
        if register == DATA:
            left[0] -= n
            if not left[0]:
                cocotb.start_soon(alarm())
        return await read(register, n)

    bus.read = last_read_fails
    try:
        data = await chip.random(count)
    except Stopped:
        assert not left[0]
    else:
        raise AssertionError(f"accepted {data.hex()}")


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def stream_speed(dut):
    """4.3 of the datasheet, with 110 kbit/s of random bits and bytes as at 400 kHz."""
    bus = await Bus(dut).start(bit_ns=12_100)
    bus.GAP = 22.5
    chip = Paddock(bus, irq_pin(dut))
    began, blocks = get_sim_time("ms"), []
    await chip.start(KEY_RANDOM | STREAM)
    for i in range(9):
        await chip.until(CAN_READ)
        if i % 4 == 0:
            blocks.append(get_sim_time("ms") - began)
        await bus.read(DATA, 8)
    first, _, third = blocks
    assert abs(first / 11 - 1) < 0.05, first
    assert abs(64 / (third - first) / 2.4 - 1) < 0.05, blocks


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def stream_refused(dut):
    """Its bit starts nothing but KEY from the generator, so no key can come out."""
    bus, chip = await two_keys(dut)
    for slot in (0, SLOT):
        for code in (ZERO, DERIVE, KEY_HOST, ENC, DEC, STOP, END):
            await chip.command(code | STREAM | slot)
            assert await chip.status() == BOTH, code
    await keys_still_work(bus, chip)


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def datasheet_example(dut):
    """The test vector in docs/datasheet.md."""
    lines = (Path(__file__).parents[2] / "docs/datasheet.md").read_text().splitlines()
    key, nonce, ad, text, sealed, tag = (
        bytes.fromhex(next(v for v in lines if v.startswith(name + "  ")).removeprefix(name).split()[0])
        for name in ("Key", "Nonce", "Associated data", "Plaintext", "Ciphertext", "Tag"))
    chip = Paddock(await Bus(dut).start())
    assert await chip.key(key)
    assert await chip.decrypt(nonce, ad, sealed + tag) == text
