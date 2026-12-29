# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""A modelled I2C host with the shortest times the standard allows.

The bus is open drain: SDA is 1 only if neither the host nor the chip pulls it
low. It checks every change of SDA by the chip: only while SCL is 0, at least
300 ns after SCL fell, and in time for the host.
"""
import random

import cocotb
from cocotb.triggers import Timer
from cocotb.utils import get_sim_time

# Shortest times in ns: SCL low, SCL high, START and STOP setup and hold,
# data setup, and the time the chip has to answer after SCL falls
TIMES = {100: (4700, 4000, 4700, 250, 3450), 400: (1300, 600, 600, 100, 900)}


class Nack(Exception):
    pass


class Host:
    def __init__(self, scl, sda, sda_low, khz=400, seed=1):
        self.scl, self.sda, self.sda_low = scl, sda, sda_low
        self.low, self.high, self.edge, self.setup, self.answer = TIMES[khz]
        self.rng = random.Random(seed)
        self.mine, self.scl_now, self.fell, self.hold = 1, 1, 0, 0
        self.checks = True      # Timing of the chip; off during its reset
        self.spike = 0          # One of this length can make SCL fall early
        self.scl.value = 1
        self.sda.value = 1
        cocotb.start_soon(self._wire())

    async def _wire(self):
        while True:
            await self.sda_low.value_change
            if self.checks:
                self._check()
            self._drive()

    def _check(self):
        assert self.scl_now == 0, "the chip changed SDA while SCL was 1"
        assert 300 - self.spike <= get_sim_time("ns") - self.fell <= self.answer

    def level(self):
        """SDA without spikes: a host has a filter of its own."""
        return int(self.mine and not self.sda_low.value)

    def _drive(self, mine=None):
        self.mine = self.mine if mine is None else mine
        self.sda.value = self.level()

    def _clock(self, level):
        self.scl_now = level
        if level:
            self.scl.value = 1
        else:
            cocotb.start_soon(self._fall())

    async def _fall(self):
        """The wires are not equal: this edge can reach the chip after a change of SDA."""
        await Timer(self.rng.randrange(1, 15_000), "ps")
        self.scl.value = 0
        self.fell = get_sim_time("ns")

    async def _wait(self, ns):
        # Odd picoseconds, so that the bus drifts against clk
        await Timer(round(ns * 1000) + self.rng.randrange(1, 7000), "ps")

    async def bit(self, value=1):
        """One clock, starting and ending with SCL low. Returns the bit on the bus."""
        # The host may change SDA together with SCL, or as late as the setup time
        wait = self.rng.choice([self.hold, self.low / 2, self.low - self.setup])
        if wait:
            await self._wait(wait)
        self._drive(value)
        await self._wait(self.low - wait)
        self._clock(1)
        await self._wait(self.high / 2)
        seen = self.level()
        await self._wait(self.high / 2)
        self._clock(0)
        return seen

    async def start(self):
        """START, or a repeated START in the middle of a transfer."""
        if not self.scl_now:
            await self._wait(self.low / 2)
            self._drive(1)
            await self._wait(self.low / 2)
            self._clock(1)
        await self._wait(self.edge)
        self._drive(0)
        await self._wait(self.edge)
        self._clock(0)

    async def stop(self):
        await self._wait(self.low / 2)
        self._drive(0)
        await self._wait(self.low / 2)
        self._clock(1)
        await self._wait(self.edge)
        self._drive(1)
        await self._wait(self.low)

    async def send(self, byte):
        """Returns True for an ACK."""
        for i in range(7, -1, -1):
            await self.bit(byte >> i & 1)
        return await self.bit() == 0

    async def receive(self, ack):
        byte = 0
        for _ in range(8):
            byte = byte << 1 | await self.bit()
        await self.bit(0 if ack else 1)
        return byte

    async def recover(self):
        """Frees the bus as the standard says: clocks until SDA is 1, at most 9,
        then a STOP. Works from any state."""
        self._drive(1)
        if self.scl_now:
            await self._wait(self.high)
            self._clock(0)
        for clocks in range(10):
            await self._wait(self.low)
            if self.level():
                break
            self._clock(1)
            await self._wait(self.high)
            self._clock(0)
        else:
            raise AssertionError("SDA is still low after 9 clocks")
        self._drive(0)
        await self._wait(self.low)
        self._clock(1)
        await self._wait(self.edge)
        self._drive(1)
        await self._wait(self.low)
        assert self.level() == 1

    async def write(self, addr, data, stop=True):
        """A whole write. Raises Nack, after a STOP, if a byte gets no ACK."""
        await self.start()
        for i, byte in enumerate([addr << 1, *data]):
            if not await self.send(byte):
                await self.stop()
                raise Nack(i)
        if stop:
            await self.stop()

    async def read(self, addr, n):
        await self.start()
        if not await self.send(addr << 1 | 1):
            await self.stop()
            raise Nack(0)
        data = [await self.receive(ack=i < n - 1) for i in range(n)]
        await self.stop()
        return data
