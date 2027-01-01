# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""The host reads and writes the registers through i2c_slave, i2c_regs, byte_fifo and shift_reg."""
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

from i2c_host import Host
from stream_check import holds
from trng_regs import ADDRESS, Reg



async def setup(dut, khz):
    dut.rst_n.value = 1     # The simulation needs an edge for a reset without a clock
    await Timer(1, "ps")
    dut.rst_n.value = 0
    dut.bit_valid.value = 0
    for name in ("trim_coarse", "trim_medium", "trim_choice", "m_trim_ready"):
        getattr(dut, name).value = 0
    await Timer(1, "ns")
    host = Host(dut.scl, dut.sda, dut.sda_low, khz)
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    cocotb.start_soon(channels(dut))
    cocotb.start_soon(holds(dut.clk, dut.wr_valid, dut.wr_ready, dut.wr_data))
    await Timer(95, "ns")
    dut.rst_n.value = 1
    await Timer(1, "us")
    return host


async def channels(dut):
    """Take a trim code after up to 16 us, as at the end of a race, and use it."""
    rng, trim = random.Random(3), [(0, 0, 0), (0, 0, 0)]
    while True:
        await dut.m_trim_valid.value_change
        await FallingEdge(dut.clk)
        valid = int(dut.m_trim_valid.value)
        if not valid:
            continue
        await Timer(rng.randrange(16), "us")
        await FallingEdge(dut.clk)
        trim[valid >> 1] = tuple(int(getattr(dut, f"m_trim_{x}").value)
                                 for x in ("coarse", "medium", "choice"))
        dut.m_trim_ready.value = valid
        await FallingEdge(dut.clk)
        dut.m_trim_ready.value = 0
        dut.trim_coarse.value = trim[1][0] << 4 | trim[0][0]
        dut.trim_medium.value = trim[1][1] << 4 | trim[0][1]
        dut.trim_choice.value = trim[1][2] << 16 | trim[0][2]


async def random_bits(dut, us, sent):
    rng = random.Random(6)
    while True:
        await Timer(round(us * 1000 * rng.uniform(0.9, 1.1)), "ns")
        await FallingEdge(dut.clk)
        sent.append(rng.getrandbits(1))
        dut.bit_data.value = sent[-1]
        dut.bit_valid.value = 1
        await FallingEdge(dut.clk)
        dut.bit_valid.value = 0


async def read(host, address, n=1):
    await host.write(ADDRESS, [address], stop=False)
    return await host.read(ADDRESS, n)


@cocotb.test(timeout_time=100, timeout_unit="ms")
@cocotb.parametrize(khz=[100, 400])
async def whole_map(dut, khz):
    host = await setup(dut, khz)
    # Everything but DATA after reset, in two long reads
    assert await read(host, 0x00, 2) == [0x00, 0x30]
    assert await read(host, 0x03, 0x1B) == [
        0x00, 0x03, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 200, 0x00, 0x00, 0x00, 0xE7,
        0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x0A, 0x00, 0x00, 0x05,
        0x00, 0x5A]
    # Write in one go, read back. The trim registers only in manual mode
    await host.write(ADDRESS, [Reg.TMAX, 77, 0xFF, 2])
    assert await read(host, 0x0B, 3) == [77, 0x00, 2]
    await host.write(ADDRESS, [Reg.CTRL, 0x04])
    await host.write(ADDRESS, [Reg.TRIM_STEP, 0x21])
    assert await read(host, 0x10) == [0]
    await host.write(ADDRESS, [Reg.MANUAL, 0x01])
    await host.write(ADDRESS, [Reg.TRIM_STEP, 0xE3, 0xCD, 0xAB])
    await Timer(20, "us")
    assert await read(host, 0x10, 4) == [0xE3, 0xCD, 0xAB, 0x01]
    await host.write(ADDRESS, [Reg.LOCK, 0x01])
    await host.write(ADDRESS, [Reg.TMAX, 5])
    assert await read(host, 0x0B) == [200] and await read(host, 0x00) == [0x14]


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def long_read(dut):
    """32 bytes at 100 kHz with a bit every 9 us: no underflow, and no bit twice."""
    host, sent = await setup(dut, 100), []
    cocotb.start_soon(random_bits(dut, 9, sent))
    await Timer(100, "us")
    await read(host, 0x01)
    data = "".join(f"{byte:08b}" for byte in await read(host, 0x02, 32))
    assert (await read(host, 0x01))[0] & 0x08 == 0
    # The bytes come in order from the stream, and never overlap
    stream, place = "".join(map(str, sent)), 0
    for i in range(0, len(data), 8):
        place = stream.index(data[i:i + 8], place) + 8


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def underflow(dut):
    """Bits that come too slowly: empty bytes read 0x00, and one flag tells it."""
    host, sent = await setup(dut, 400), []
    cocotb.start_soon(random_bits(dut, 9, sent))
    await Timer(100, "us")
    await read(host, 0x01)
    assert 0 in await read(host, 0x02, 16)
    assert (await read(host, 0x01))[0] & 0x08
    assert (await read(host, 0x01))[0] & 0x08 == 0


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def full_buffer(dut):
    """LEVEL goes up to 16. Then 16 bytes at 400 kHz have no gap, are the oldest ones, and
    none of them is lost or comes twice."""
    host, sent = await setup(dut, 400), []
    cocotb.start_soon(random_bits(dut, 5, sent))
    while (await read(host, Reg.LEVEL))[0] < 16:
        await Timer(20, "us")
    await Timer(500, "us")
    assert await read(host, Reg.LEVEL) == [16]
    data = await read(host, Reg.DATA, 16)
    assert "".join(f"{byte:08b}" for byte in data) == "".join(map(str, sent[:128]))
    assert (await read(host, Reg.STATUS))[0] & 0x08 == 0
