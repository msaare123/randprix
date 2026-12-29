# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""The whole chip through its pins, as RTL and as the gate-level netlist, for the
tests in test/top. Only the racers are simulated ones."""
import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, First, Timer

from i2c_host import Host
from model.mock_ring import Racer
from paddock_host import ADDRESS as PADDOCK_ADDRESS
from racer_mock import load
from trng_regs import ADDRESS, Mode, Reg, Status, usable

GATES = os.environ.get("GATES") == "yes"
INHIBIT = 0x04                  # ui_in
READY_PIN, ALARM_PIN = 4, 5     # Positions in uo_out
DEBUG_PINS = 0xCF               # uo_out, only used in RAW and LAP
IRQ_G, IRQ_P = 1, 8             # Bits of uio_oe


def find_racers(dut):
    if not GATES:
        return [g.racer_ch_inst.racer_inst for g in dut.user_project.trng_core_inst.g_racer]
    found = [h for h in dut.user_project if h._name.strip().endswith(".racer_inst")]
    assert found, "no racers in the netlist"
    for handle in found:
        list(handle)        # cocotb finds what is inside such a name only this way
    return sorted(found, key=lambda h: h._name)


class Chip:
    def __init__(self, dut):
        self.dut, self.racers = dut, find_racers(dut)

    async def start(self, *racers, khz=400, address=0):
        dut = self.dut
        self.low_address = address
        self.address = ADDRESS | address
        dut.clk.value = 0
        dut.rst_n.value = 0
        dut.ui_in.value = address
        await Timer(1, "ns")
        for i, handle in enumerate(self.racers):
            load(handle, racers[i % len(racers)] if racers else Racer(offset_ps=5.0), seed=i + 1)
        self.host = Host(dut.scl, dut.sda, dut.sda_low, khz)
        self.clock = cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
        await Timer(105, "ns")
        dut.rst_n.value = 1
        await Timer(1, "us")
        cocotb.start_soon(self.pins())

    async def pins(self):
        """Always true of the pins: nothing driven high, SCL and unused pins not driven."""
        dut = self.dut
        while True:
            assert int(dut.uo_out.value) & 0x0C == 0
            assert int(dut.uio_oe.value) & 0xF4 == 0
            assert dut.uio_out.value == 0
            await First(dut.uo_out.value_change, dut.uio_oe.value_change, dut.uio_out.value_change)

    async def calibrate(self):
        """RUN, then all racers from their present trim, which is good."""
        await self.write(Reg.CTRL, Mode.RUN)
        await self.write(Reg.CAL, self.all_racers)
        while (await self.read(Reg.CAL))[0]:
            await Timer(20, "us")
        assert (await self.read(Reg.STATUS))[0] & (0xF0 | Status.ALARM) == usable(self.all_racers)

    async def write(self, *data):
        await self.host.write(self.address, data)

    async def read(self, register, n=1):
        await self.host.write(self.address, [register], stop=False)
        return await self.host.read(self.address, n)

    async def results(self, i, log):
        """What a ring did in each race, seen on the ring itself."""
        ring = self.racers[i]
        while True:
            await FallingEdge(ring.running)
            if ring.start.value:
                await Timer(10, "ns")       # The counter ripples
                log.append(int(ring.winner.value) << 14 | int(ring.count.value))
            else:
                log.append(1 << 15)

    @property
    def all_racers(self):
        """One bit per racer."""
        return (1 << len(self.racers)) - 1

    def stopped(self):
        return not any(int(r.running.value) for r in self.racers)


class CryptoBus:
    """The second device, on the same bus."""

    def __init__(self, chip):
        self.host, self.address = chip.host, PADDOCK_ADDRESS | chip.low_address

    async def write(self, register, data):
        await self.host.write(self.address, [register, *data])

    async def read(self, register, n):
        await self.host.write(self.address, [register], stop=False)
        return await self.host.read(self.address, n)


def quick_racer(slower=1):
    """Good without a trim: 1100 laps on average. `slower` stretches every time alike."""
    return Racer(offset_ps=0.364 * slower, noise_ps=0.12 * slower, lap_ps=1000.0 * slower,
                 close_ps=100.0 * slower)


def irq_pins(dut):
    return int(dut.uio_oe.value) & (IRQ_G | IRQ_P)


def irq_wait(dut, pins=IRQ_P):
    async def wait():
        while not irq_pins(dut) & pins:
            await dut.uio_oe.value_change
    return wait
