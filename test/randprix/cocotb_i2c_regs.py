# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""i2c_regs against its Python reference, with random transfers and flags."""
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly

from model.i2c_regs import Regs, State

FLAGS = "usable", "health_fail", "tune_fail", "spread_warning", "spread_fail", "cal_pending"
LEVELS = *FLAGS, "alarm", "level", "lap_time"
BITS = {"alarm": 1, "level": 5, "lap_time": 8}
SETTINGS = {"mode": "mode", "racer_sel": "sel", "auto_cal": "auto_cal", "trim_dir": "pol",
            "enable": "enable", "tmax": "tmax", "min_laps": "min_laps",
            "manual": "manual", "lock": "lock", "irq_low": "irq_pin"}


class Bench:
    """Runs every byte on the block and on the model, and plays the other blocks."""

    def __init__(self, dut, seed):
        self.dut, self.rng = dut, random.Random(seed)
        self.n = len(dut.usable)
        self.model, self.taken, self.random = Regs(self.n), [], None

    async def reset(self):
        dut = self.dut
        dut.rst_n.value = 0
        for name in ("active", "s_wr_axis_tvalid", "m_rd_axis_tready", "s_rand_axis_tvalid",
                     "m_trim_ready"):
            getattr(dut, name).value = 0
        self.model, self.taken = Regs(self.n), []
        self.model.state.alarm = self.rng.getrandbits(1)    # On from the start: no event
        self.drive()
        for _ in range(3):
            await FallingEdge(dut.clk)
        dut.rst_n.value = 1
        await FallingEdge(dut.clk)
        self.model.update()

    def drive(self):
        state = self.model.state
        for name in LEVELS:
            getattr(self.dut, name).value = getattr(state, name)
        self._trim(state.trim)

    def _trim(self, trim):
        trim = trim[:self.n]
        self.dut.trim_coarse.value = sum((t[0] & 15) << 4 * i for i, t in enumerate(trim))
        self.dut.trim_medium.value = sum((t[1] & 15) << 4 * i for i, t in enumerate(trim))
        self.dut.trim_choice.value = sum(t[2] << 16 * i for i, t in enumerate(trim))

    async def take_commands(self):
        """A calibration is taken at once, a trim after a random time. It may not change."""
        dut, held = self.dut, {}
        while True:
            await FallingEdge(dut.clk)
            trim, cal = (int(getattr(dut, f"m_{x}_valid").value) for x in ("trim", "cal"))
            offers = {}
            if trim:
                offers["trim"] = ("trim", {1: 0, 2: 1, 4: 2, 8: 3}[trim],
                                  (dut.m_trim_coarse.value.to_signed(),
                                   dut.m_trim_medium.value.to_signed(), int(dut.m_trim_choice.value)))
            if cal:
                offers["cal"] = ("cal", int(dut.m_cal_racers.value), int(dut.m_cal_full.value))
            for name, offer in held.items():
                assert offers.get(name) == offer, "a waiting command changed"
            if trim:
                assert dut.s_wr_axis_tready.value == 0
            ready = {name for name in offers if name == "cal" or self.rng.random() < 0.2}
            held = {name: offer for name, offer in offers.items() if name not in ready}
            dut.m_trim_ready.value = trim if "trim" in ready else 0
            self.taken += [offers[name] for name in ready]
            if "trim" in ready:
                await FallingEdge(dut.clk)
                dut.m_trim_ready.value = 0
                self._trim(self.model.state.trim)   # The channel uses it from now on

    async def idle(self, most=3):
        for _ in range(self.rng.randrange(most + 1)):
            await FallingEdge(self.dut.clk)

    async def begin(self):
        self.dut.active.value = 1
        self.model.begin()
        await FallingEdge(self.dut.clk)

    async def end(self):
        self.dut.active.value = 0
        await FallingEdge(self.dut.clk)

    async def write(self, byte):
        dut = self.dut
        dut.s_wr_axis_tdata.value = byte
        dut.s_wr_axis_tvalid.value = 1
        while not dut.s_wr_axis_tready.value:
            await FallingEdge(dut.clk)
        self.model.write(byte)
        await FallingEdge(dut.clk)
        dut.s_wr_axis_tvalid.value = 0

    async def read(self):
        dut = self.dut
        self.random = self.rng.choice([None, self.rng.getrandbits(8)])
        dut.s_rand_axis_tvalid.value = self.random is not None
        dut.s_rand_axis_tdata.value = self.random if self.random is not None else 0xA6
        dut.m_rd_axis_tready.value = 1
        await ReadOnly()
        assert dut.m_rd_axis_tvalid.value == 1
        seen, taken = int(dut.m_rd_axis_tdata.value), int(dut.s_rand_axis_tready.value)
        address = self.model.pointer
        want = self.model.read(self.random)
        assert seen == want, f"register {address:#04x}: {seen:#04x}, expected {want:#04x}"
        assert taken == (address == 0x02)
        await FallingEdge(dut.clk)
        dut.m_rd_axis_tready.value = 0
        return seen

    async def settle(self):
        """All commands taken, and the same state on both sides."""
        for _ in range(200):
            if len(self.taken) == len(self.model.commands):
                break
            await FallingEdge(self.dut.clk)
        await FallingEdge(self.dut.clk)
        await FallingEdge(self.dut.clk)
        assert self.taken == self.model.commands
        for port, name in SETTINGS.items():
            assert getattr(self.dut, port).value == getattr(self.model, name), port

    async def change_flags(self):
        rng, s = self.rng, self.model.state
        for name in rng.sample(LEVELS, rng.randrange(1, 4)):
            setattr(s, name, rng.getrandbits(BITS.get(name, self.n)))
        self.drive()
        self.model.update()
        await FallingEdge(self.dut.clk)


@cocotb.test(timeout_time=100, timeout_unit="ms")
@cocotb.parametrize(seed=[1, 2])
async def same_as_the_model(dut, seed):
    bench, rng = Bench(dut, seed), random.Random(seed)
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    await bench.reset()
    cocotb.start_soon(bench.take_commands())
    kinds = set()
    for run in range(40):
        for step in range(60):
            if rng.random() < 0.3:
                await bench.change_flags()
            await bench.begin()
            if rng.random() < 0.8:
                # Mostly the writable registers; LOCK rarely, late in the run
                address = rng.choice([0, 0, 3, 4, 0xB, 0xD, 0x10, 0x11, 0x12, 0x13, 0x13, 0x1A,
                                      0x1B, rng.randrange(0x17), rng.randrange(0x18, 0x100)])
                if step > 40 and rng.random() < 0.05:
                    address = 0x17
                await bench.write(address)
                for _ in range(rng.choice([0, 1, 1, 2, 4])):
                    if address + 4 < 0x17 or address >= 0x17:
                        await bench.idle()
                        await bench.write(rng.getrandbits(8))
            if rng.random() < 0.5:
                await bench.end()
                await bench.idle()
                await bench.begin()
                for _ in range(rng.choice([1, 2, 5, 20])):
                    await bench.settle()    # A trim in use must be read back
                    await bench.read()
                    await bench.settle()
            await bench.end()
            await bench.settle()
        kinds |= {c[0] for c in bench.taken}
        await bench.reset()
    assert kinds == {"trim", "cal"}


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def event_wins_over_clear(dut):
    """A failure in the same clock as the clear of the one before is not lost."""
    bench = Bench(dut, 1)
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    for clock in range(4):
        await bench.reset()
        dut.health_fail.value = 1
        await FallingEdge(dut.clk)
        await FallingEdge(dut.clk)
        assert dut.irq_low.value == 1
        dut.active.value = 1
        await FallingEdge(dut.clk)
        for i, byte in enumerate((0x1A, 0x01)):
            dut.s_wr_axis_tdata.value = byte
            dut.s_wr_axis_tvalid.value = 1
            if i == clock:
                dut.tune_fail.value = 1
            await FallingEdge(dut.clk)
        dut.s_wr_axis_tvalid.value = 0
        if clock == 2:
            dut.tune_fail.value = 1
        await FallingEdge(dut.clk)
        await FallingEdge(dut.clk)
        # Before the clear it is cleared too; with it or after it, it stays
        assert dut.irq_low.value == (clock in (1, 2)), clock


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def last_byte_may_come_after_the_transfer(dut):
    """The byte that waited behind a command is data, not a pointer."""
    bench = Bench(dut, 2)
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    await bench.reset()
    for data in ((0x13, 0x01), (0x11, 0x5A)):   # MANUAL, then CHOICE_A, and nobody takes it
        await bench.begin()
        for byte in data:
            await bench.write(byte)
        if data[0] == 0x13:
            await bench.end()
    dut.s_wr_axis_tdata.value = 0xC3            # CHOICE_B
    dut.s_wr_axis_tvalid.value = 1
    await FallingEdge(dut.clk)
    dut.active.value = 0
    for _ in range(5):
        assert dut.s_wr_axis_tready.value == 0
        await FallingEdge(dut.clk)
    dut.m_trim_ready.value = 1
    await FallingEdge(dut.clk)
    dut.m_trim_ready.value = 0
    await FallingEdge(dut.clk)
    dut.s_wr_axis_tvalid.value = 0
    await FallingEdge(dut.clk)
    assert dut.m_trim_valid.value == 1 and int(dut.m_trim_choice.value) >> 8 == 0xC3
