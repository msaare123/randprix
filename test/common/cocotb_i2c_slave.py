# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""i2c_slave with a modelled host on one side and a byte source and sink on the other.

Runs with one and with two devices. Each test talks to one of them, the last one
unless it says otherwise. The others offer wrong bytes and must stay silent.
"""
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, First, ReadOnly, RisingEdge, Timer

from i2c_host import Host, Nack

class Bytes:
    """The register side. log holds "begin", "end" and every written byte of the
    device that is being tested."""

    def __init__(self, dut, pins):
        self.dut, self.pins, self.n = dut, pins, len(dut.active)
        self.log, self.sent, self.take = [], 0, True
        self._dev, self._source = self.n - 1, []
        dut.m_axis_tready.value = 0
        self._offer()
        cocotb.start_soon(self._run())

    @property
    def addr(self):
        return 0x28 | self.dev << 2 | self.pins

    @property
    def dev(self):
        return self._dev

    @dev.setter
    def dev(self, dev):
        self._dev = dev
        self._offer()

    @property
    def source(self):
        """Bytes that wait to be sent."""
        return self._source

    @source.setter
    def source(self, data):
        self._source = data
        self._offer()

    def _offer(self):
        # Wrong bytes from the other devices, and from this one without tvalid
        data, valid = [0xA6] * self.n, [1] * self.n
        valid[self.dev] = int(bool(self.source))
        if self.source:
            data[self.dev] = self.source[0]
        self.dut.s_axis_tdata.value = int.from_bytes(data, "little")
        self.dut.s_axis_tvalid.value = sum(v << i for i, v in enumerate(valid))

    async def _run(self):
        dut, rng, active, held = self.dut, random.Random(9), 0, None
        outputs = dut.active, dut.m_axis_tvalid, dut.s_axis_tready
        while True:
            # Nothing can happen until an output changes. Then go clock by clock
            await First(*(x.value_change for x in outputs))
            valid = taken = 1
            while valid or taken:
                await FallingEdge(dut.clk)
                ready = self.take and rng.random() < 0.3
                mine, every = 1 << self.dev, (1 << self.n) - 1
                dut.m_axis_tready.value = every if ready else every ^ mine
                self._offer()
                offer = bool(self.source)
                await ReadOnly()
                now, valid, taken = (int(x.value) for x in outputs)
                assert (now | valid | taken) & ~mine == 0, "another device was connected"
                if now != active:
                    active = now
                    self.log.append("begin" if active else "end")
                data = int(dut.m_axis_tdata.value) >> 8 * self.dev & 0xFF if valid else None
                if dut.rst_n.value:
                    assert held is None or data == held, "a waiting byte changed"
                held = data
                if valid and ready:
                    self.log.append(data)
                    held = None
                if offer and taken:
                    self.source.pop(0)
                    self.sent += 1

    def new(self):
        log, self.log = self.log, []
        return log


async def setup(dut, khz=400, pins=0, seed=1):
    dut.rst_n.value = 1     # The simulation needs an edge for a reset without a clock
    await Timer(1, "ps")
    dut.rst_n.value = 0
    dut.addr_low.value = pins
    await Timer(1, "ns")
    host, regs = Host(dut.scl, dut.sda, dut.sda_low, khz, seed), Bytes(dut, pins)
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    await Timer(95, "ns")
    dut.rst_n.value = 1
    await Timer(1, "us")
    return host, regs


@cocotb.test(timeout_time=100, timeout_unit="ms")
@cocotb.parametrize(
    (("khz", "pins"), [(400, 0), (400, 1), (400, 2), (400, 3), (100, 2)]))
async def writes_and_reads(dut, khz, pins):
    rng = random.Random(pins)
    host, regs = await setup(dut, khz, pins, seed=pins)
    addr = regs.addr
    for _ in range(12):
        data = [rng.getrandbits(8) for _ in range(rng.randrange(6))]
        await host.write(addr, data)
        assert regs.new() == ["begin", *data, "end"]

        data = [rng.getrandbits(8) for _ in range(rng.randrange(1, 6))]
        regs.source, regs.sent = data + [0x55], 0
        assert await host.read(addr, len(data)) == data
        # A byte is taken only after the one before it was acknowledged
        assert regs.sent == len(data) and regs.new() == ["begin", "end"]


@cocotb.test(timeout_time=100, timeout_unit="ms")
@cocotb.parametrize(khz=[100, 400])
async def repeated_start(dut, khz):
    """Pointer write, then a read without a STOP between them."""
    host, regs = await setup(dut, khz)
    for pointer in range(10):
        await host.write(regs.addr, [pointer], stop=False)
        regs.source = [0xC3, pointer]
        assert await host.read(regs.addr, 2) == [0xC3, pointer]
        assert regs.new() == ["begin", pointer, "end", "begin", "end"]


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def other_addresses(dut):
    """All of them, so also 0x2C to 0x2F and the general call."""
    host, regs = await setup(dut)
    regs.source = [0]
    ours = {0x28 | dev << 2: dev for dev in range(regs.n)}
    for addr in range(128):
        regs.dev = ours.get(addr, 0)
        for read in (0, 1):
            await host.start()
            assert await host.send(addr << 1 | read) == (addr in ours)
            if addr not in ours:
                # The rest of a transfer to another chip is ignored too
                assert not await host.send(0x28 << 1)
                assert regs.new() == []
            elif read:
                await host.receive(ack=False)
            await host.stop()
            regs.log.clear()


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def devices_take_turns(dut):
    """Every transfer reaches its own device, also after a repeated START."""
    host, regs = await setup(dut, pins=1)
    rng = random.Random(5)
    for _ in range(40):
        regs.dev = rng.randrange(regs.n)
        data = [rng.getrandbits(8) for _ in range(2)]
        await host.write(regs.addr, data, stop=False)
        log = regs.new()
        assert log == ["begin", *data]
        await host.start()              # Ends the transfer before the switch
        await Timer(300, "ns")
        assert regs.new() == ["end"]
        regs.dev = rng.randrange(regs.n)
        regs.source = [data[0] ^ 0xFF]
        assert await host.read(regs.addr, 1) == [data[0] ^ 0xFF]
        assert regs.new() == ["begin", "end"]


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def cut_off_bytes(dut):
    """START or STOP after any number of bits: no byte, and the next transfer works."""
    host, regs = await setup(dut)
    for bits in range(8):
        for again in (False, True):
            await host.write(regs.addr, [0x11], stop=False)
            for _ in range(bits):
                await host.bit(1)
            if not again:
                await host.stop()
            await host.write(regs.addr, [0x22])
            assert regs.new() == ["begin", 0x11, "end", "begin", 0x22, "end"]


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def host_reset_during_a_read(dut):
    """The host forgets a read while the chip holds SDA low: 9 clocks free the bus."""
    host, regs = await setup(dut)
    for bits in range(1, 9):
        regs.source = [0x00]
        await host.start()
        assert await host.send(regs.addr << 1 | 1)
        for _ in range(bits):
            await host.bit()
        for _ in range(9):
            await host.bit()
        assert dut.sda_low.value == 0
        await host.stop()
        regs.source, regs.log = [], []
        await host.write(regs.addr, [bits])
        assert regs.new() == ["begin", bits, "end"]


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def spikes(dut):
    """Spikes of 50 ns on either wire are ignored, in all parts of a transfer."""
    host, regs = await setup(dut)
    rng = random.Random(4)

    async def disturb(wire, level):
        while True:
            await Timer(rng.randrange(200_000, 700_000), "ps")
            old = level()
            wire.value = 1 - old
            await Timer(50, "ns")
            wire.value = level()

    cocotb.start_soon(disturb(dut.scl, lambda: host.scl_now))
    cocotb.start_soon(disturb(dut.sda, host.level))
    # Slower than 400 kHz and with the hold time of a real host, so that a spike
    # beside an edge does not break the timing itself
    host.low, host.high, host.edge, host.setup, host.hold = 2600, 2600, 2600, 500, 300
    host.spike = 50
    for _ in range(40):
        data = [rng.getrandbits(8) for _ in range(3)]
        await host.write(regs.addr, data)
        assert regs.new() == ["begin", *data, "end"]


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def register_side_too_slow(dut):
    host, regs = await setup(dut)
    regs.source = [0x12]
    assert await host.read(regs.addr, 3) == [0x12, 0x00, 0x00]
    assert await host.read(regs.addr, 1) == [0x00]       # Not the address
    # A byte that comes while another one is being sent waits for the next ACK
    for late in range(1, 8):
        await host.start()
        assert await host.send(regs.addr << 1 | 1)
        for i in range(8):
            if i == late:
                regs.source = [0xFF]
            assert await host.bit() == 0
        await host.bit(0)
        assert await host.receive(ack=False) == 0xFF
        await host.stop()

    regs.new()
    regs.take = False
    try:
        await host.write(regs.addr, [0x99, 0x77])
        raise AssertionError("ACK although the byte before was not taken")
    except Nack as nack:
        assert nack.args == (2,)
    # The byte still waits, unchanged. Until it is taken, the chip does not answer
    try:
        await host.write(regs.addr, [0x55])
        raise AssertionError("answered with a byte waiting")
    except Nack as nack:
        assert nack.args == (0,)
    regs.take = True
    await Timer(1, "us")
    assert regs.new() == ["begin", "end", 0x99]
    await host.write(regs.addr, [0x55])
    assert regs.new() == ["begin", 0x55, "end"]


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def reset_releases_the_bus(dut):
    host, regs = await setup(dut)
    regs.source = [0x00]
    await host.start()
    await host.send(regs.addr << 1 | 1)
    await host.bit()
    await RisingEdge(dut.clk)
    await Timer(3, "ns")
    assert dut.sda_low.value == 1
    host.checks = False
    dut.rst_n.value = 0
    await Timer(1, "ns")
    assert dut.sda_low.value == 0 and dut.active.value == 0
    # In reset the chip does not answer
    for _ in range(20):
        await host.bit()
        assert dut.sda_low.value == 0


# What locks up I2C chips in practice. After each of these the bus must be free
# again, and a normal transfer must work


async def works(host, regs, rng):
    await Timer(1, "us")
    regs.source, regs.log = [], []
    data = [rng.getrandbits(8) for _ in range(2)]
    await host.write(regs.addr, data)
    assert regs.new() == ["begin", *data, "end"]
    regs.source = [data[1]]
    assert await host.read(regs.addr, 1) == [data[1]]


@cocotb.test(timeout_time=100, timeout_unit="ms")
@cocotb.parametrize(read=[0, 1], scl_high=[0, 1])
async def stuck_host_crash(dut, read, scl_high):
    """The host stops after any number of clocks, with SCL low or high."""
    rng = random.Random(read)
    host, regs = await setup(dut)
    for clocks in range(20):
        regs.source = [0x00, 0x00]
        await host.start()
        # Address, then two bytes of zeros: the longest time with SDA low
        bits = [(regs.addr << 1 | read) >> i & 1 for i in range(7, -1, -1)] + [1]
        bits += ([1] * 8 + [0]) * 2 if read else ([0] * 8 + [1]) * 2
        for bit in bits[:clocks]:
            await host.bit(bit)
        if scl_high:
            await Timer(host.low, "ns")
            host._clock(1)
            await Timer(host.high, "ns")
        await host.recover()
        await works(host, regs, rng)


@cocotb.test(timeout_time=100, timeout_unit="ms")
@cocotb.parametrize(seed=[1, 2, 3, 4])
async def stuck_noise(dut, seed):
    """Random edges on both wires in any part of a transfer, from 5 ns to 3 us apart."""
    rng = random.Random(seed)
    host, regs = await setup(dut, seed=seed)
    host.checks = False         # The shortest times are broken on purpose
    for _ in range(25):
        read = rng.getrandbits(1)
        regs.source = [rng.choice([0x00, rng.getrandbits(8)]) for _ in range(8)]
        await host.start()
        for i in range(7, -1, -1):
            await host.bit((regs.addr << 1 | read) >> i & 1)
        for _ in range(rng.randrange(20)):
            await host.bit(rng.getrandbits(1))
        await Timer(20, "ns")   # The last falling edge has arrived
        for _ in range(rng.randrange(20, 150)):
            if rng.getrandbits(1):
                host.scl_now ^= 1
                dut.scl.value = host.scl_now
            else:
                host._drive(1 - host.mine)
            await Timer(round(5000 * 600 ** rng.random()), "ps")
        await host.recover()
        await works(host, regs, rng)


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def stuck_missing_nack(dut):
    """The host answers its last byte with ACK, so the chip starts another one."""
    rng = random.Random(7)
    host, regs = await setup(dut)
    for extra in ([], [0x00], [0x7F], [0x80], [0xFF]):
        regs.source = [0x5A, *extra]
        await host.start()
        assert await host.send(regs.addr << 1 | 1)
        assert await host.receive(ack=True) == 0x5A
        await host.recover()
        await works(host, regs, rng)


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def stuck_chip_reset(dut):
    """The chip is reset in the middle of a transfer, which the host then finishes."""
    rng = random.Random(8)
    host, regs = await setup(dut)
    host.checks = False
    for _ in range(40):
        regs.source = [0x00] * 4
        read, bit = rng.getrandbits(1), rng.randrange(27)

        async def reset(after):
            await Timer(after, "ps")
            dut.rst_n.value = 0
            await Timer(rng.randrange(10_000, 3_000_000), "ps")
            dut.rst_n.value = 1

        cocotb.start_soon(reset(rng.randrange(1, 2_000_000 * (bit + 1))))
        await host.start()
        await host.send(regs.addr << 1 | read)
        for _ in range(2):
            await (host.receive(ack=True) if read else host.send(rng.getrandbits(8)))
        await Timer(5, "us")
        while not dut.rst_n.value:
            await Timer(1, "us")
        await host.recover()
        # The reset may still be on its way after a short transfer
        await Timer(60, "us")
        await works(host, regs, rng)


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def stuck_slow_or_odd_bus(dut):
    rng = random.Random(9)
    host, regs = await setup(dut)

    # The host pauses for a long time in the middle of a byte, then goes on
    regs.source = [0x3C]
    await host.start()
    assert await host.send(regs.addr << 1 | 1)
    byte = 0
    for i in range(8):
        if i in (2, 5):
            await Timer(300, "us")
        byte = byte << 1 | await host.bit()
    await host.bit(1)
    await host.stop()
    assert byte == 0x3C

    # START and STOP without anything between them, and many STARTs in a row
    for _ in range(5):
        await host.start()
        await host.stop()
    for _ in range(20):
        await host.start()
    await host.stop()
    await works(host, regs, rng)

    # Another chip holds SDA low while the clock runs
    regs.new()
    await host.start()
    for _ in range(100):
        await host.bit(0)
    assert regs.new() == [] and dut.sda_low.value == 0
    await host.stop()
    await works(host, regs, rng)

    # The host goes on clocking after its NACK
    regs.source = [0x00] * 4
    await host.start()
    assert await host.send(regs.addr << 1 | 1)
    await host.receive(ack=False)
    for _ in range(30):
        assert await host.bit(1) == 1
    await host.stop()
    await works(host, regs, rng)
