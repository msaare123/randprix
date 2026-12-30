# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""pd_ascon as its user sees it: streams in, streams out. The right answers
come from model/ascon.py, which passes all official vectors."""
import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

from cocotb_ascon_perm import settled, share
from model.ascon import decrypt, encrypt, run, xof128
from model.tests.test_ascon import official

XOF, FILL, ENC, DEC = range(4)


def bits(data):
    return [byte >> i & 1 for byte in data for i in range(8)]


def pack(stream):
    return bytes(sum(bit << i for i, bit in enumerate(stream[n:n + 8])) for n in range(0, len(stream), 8))


class Bench:
    """Everything around the core but the key slot, which is a real one."""

    def __init__(self, dut, rng, slow):
        self.dut, self.rng, self.slow, self.out = dut, rng, slow, []

    async def start(self):
        dut = self.dut
        dut.rst_n.value = 0
        for name in ("s_cmd_op", "s_cmd_valid", "s_xof_out", "s_stop_valid", "s_data_bit", "s_data_end", "s_data_look",
                     "s_data_key", "s_data_valid", "m_data_ready"):
            getattr(dut, name).value = 0
        cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
        for _ in range(3):
            await FallingEdge(dut.clk)
        dut.rst_n.value = 1
        await RisingEdge(dut.clk)

    async def wait(self):
        """A few clocks. Cheaper than looking at every one."""
        await Timer(300, "ns")
        await RisingEdge(self.dut.clk)

    async def pause(self):
        if self.slow and self.rng.random() < 0.1:
            for _ in range(self.rng.randrange(1, 20)):
                await RisingEdge(self.dut.clk)

    def slot(self):
        return int(self.dut.slot_inst.bits.value).to_bytes(16, "little")

    async def command(self, op):
        dut = self.dut
        dut.s_cmd_op.value = op
        dut.s_cmd_valid.value = 1
        await settled(dut.clk, dut.s_cmd_ready)
        await RisingEdge(dut.clk)
        dut.s_cmd_valid.value = 0

    async def stop(self):
        """Then everything must be erased, but the slot must be as before."""
        dut = self.dut
        dut.s_stop_valid.value = 1
        await settled(dut.clk, dut.s_stop_ready)
        await RisingEdge(dut.clk)
        dut.s_stop_valid.value = 0
        await self.idle()
        assert not dut.tag_ok.value

    async def beat(self, bit=0, end=0, look=0):
        """One data beat. Text and keystream come out in the same clock."""
        dut = self.dut
        dut.s_data_bit.value = bit
        dut.s_data_end.value = end
        dut.s_data_look.value = look
        dut.s_data_valid.value = 1
        if look:
            await self.pause()          # The core waits for room
        dut.m_data_ready.value = 1
        await settled(dut.clk, dut.s_data_ready)
        if dut.m_data_valid.value:
            self.out.append(int(dut.m_data_bit.value))
        await RisingEdge(dut.clk)
        dut.s_data_valid.value = 0
        dut.m_data_ready.value = 0
        await self.pause()

    async def send(self, data):
        for bit in bits(data):
            await self.beat(bit)

    async def received(self, count):
        """The next bytes that come out, also those of the tag."""
        dut = self.dut
        while len(self.out) < 8 * count:
            await self.pause()
            dut.m_data_ready.value = 1
            await settled(dut.clk, dut.m_data_valid)
            self.out.append(int(dut.m_data_bit.value))
            await RisingEdge(dut.clk)
            dut.m_data_ready.value = 0
        data = pack(self.out[:8 * count])
        del self.out[:8 * count]
        return data

    async def fill(self, key):
        await self.command(FILL)
        await self.send(key)
        await self.idle()
        assert not self.out and self.slot() == key

    async def text(self, data, look):
        """Sends the text and returns the output. With look the bench does the
        XOR, as a host without a buffer on the chip would."""
        if not look:
            await self.send(data)
            return await self.received(len(data))
        out = b""
        for i in range(0, len(data), 16):
            block = data[i:i + 16]
            for _ in range(8 * len(block)):
                await self.beat(self.rng.getrandbits(1), look=1)
            stream = await self.received(len(block))
            out += bytes(a ^ b for a, b in zip(stream, block))
            await self.send(block)
            await self.received(len(block))
        return out

    async def aead(self, op, key, nonce, ad, text, tag=b"", look=False):
        await self.fill(key)
        await self.command(op)
        await self.send(nonce)
        await self.send(ad)
        await self.beat(0, end=1)
        assert not self.out             # Nothing leaves before the text
        out = await self.text(text, look)
        await self.beat(0, end=1)
        if op == ENC:
            out += await self.received(16)
        else:
            await self.send(tag)
        await self.idle()
        assert self.slot() == key       # Back in its place
        assert not self.out
        return out if op == ENC else (out, int(self.dut.tag_ok.value))

    async def xof(self, message, size):
        await self.command(XOF)
        await self.send(message)
        await self.beat(0, end=1)
        # The slot holds the last two blocks of 64 bits
        dut, out = self.dut, b""
        while not dut.filling.value:
            await self.wait()
        while len(out) < size:
            for _ in range(2):
                while dut.busy.value:
                    await self.wait()
                while not dut.busy.value:
                    await self.wait()
            out += self.slot()
        assert not self.out             # Nothing of it is seen outside
        await self.stop()
        return out[:size]

    async def idle(self):
        """Waits for the end, and checks that nothing is left inside."""
        dut = self.dut
        while not dut.s_cmd_ready.value:
            await self.wait()
        await FallingEdge(dut.clk)
        if "SHARE" not in os.environ:
            core = dut.ascon_inst.perm_inst
            for ring in [*(core.g_row[i].row_inst for i in range(5)), *(core.g_line[i].line_inst for i in range(2))]:
                assert int(ring.bits.value) == int(ring.spare.value) == 0
            assert int(dut.ascon_inst.index.value) == 0
        await RisingEdge(dut.clk)


async def bench(dut, seed=1, slow=False):
    b = Bench(dut, random.Random(seed), slow)
    await b.start()
    return b


# Lengths of associated data and text around the ends of the blocks
LENGTHS = [(0, 0), (1, 16), (16, 1), (17, 15), (15, 33)]


@cocotb.test(timeout_time=1, timeout_unit="sec")
@cocotb.parametrize(lengths=range(len(LENGTHS)))
async def same_as_the_model(dut, lengths):
    """Encrypts by stream and decrypts by looking, or the other way round, with
    pauses everywhere."""
    b = await bench(dut, lengths, slow=True)
    key, nonce = b.rng.randbytes(16), b.rng.randbytes(16)
    ad, text = map(b.rng.randbytes, LENGTHS[lengths])
    sealed = run(encrypt(key, nonce, ad, text))
    look = bool(lengths % 2)
    assert await b.aead(ENC, key, nonce, ad, text, look=look) == sealed
    assert await b.aead(DEC, key, nonce, ad, sealed[:-16], sealed[-16:], look=not look) == (text, 1)


@cocotb.test(timeout_time=1, timeout_unit="sec")
@cocotb.parametrize(place=["tag first", "tag last", "text"])
async def wrong_tag(dut, place):
    b = await bench(dut)
    key, nonce, ad, text = b.rng.randbytes(16), b.rng.randbytes(16), b"", b"race"
    sealed = bytearray(run(encrypt(key, nonce, ad, text)))
    sealed[{"tag first": -16, "tag last": -1, "text": 0}[place]] ^= 0x80 if place == "tag last" else 1
    assert run(decrypt(key, nonce, ad, bytes(sealed))) is None
    assert (await b.aead(DEC, key, nonce, ad, bytes(sealed[:-16]), bytes(sealed[-16:])))[1] == 0


@cocotb.test(timeout_time=1, timeout_unit="sec")
@cocotb.parametrize(length=[0, 8, 11])
async def xof(dut, length):
    b = await bench(dut, length, slow=True)
    message = b.rng.randbytes(length)
    assert await b.xof(message, 20) == run(xof128(message, 20))


@cocotb.test(timeout_time=1, timeout_unit="sec")
async def xof_out(dut):
    """The output leaves instead, with pauses, and the slot never moves."""
    b = await bench(dut, slow=True)
    key, message = b.rng.randbytes(16), b.rng.randbytes(80)
    await b.fill(key)
    dut.s_xof_out.value = 1
    await b.command(XOF)
    await b.send(message)
    await b.beat(0, end=1)
    assert await b.received(20) == run(xof128(message, 20))
    assert b.slot() == key and not dut.filling.value
    await b.stop()
    dut.s_xof_out.value = 0
    assert b.slot() == key
    assert await b.xof(b"next", 16) == run(xof128(b"next", 16))


@cocotb.test(timeout_time=1, timeout_unit="sec")
@cocotb.parametrize(clocks=[7, 900, 5_000, 25_700, 34_000])
async def stop_anywhere(dut, clocks):
    """During the key, the nonce, a permutation, the key again, and later.
    Everything is erased but the slot, and the next operation is right."""
    b = await bench(dut, clocks)
    key = b.rng.randbytes(16)
    await b.fill(key)
    await b.command(DEC)

    async def data():
        await b.send(bytes(16))
        await b.beat(end=1)
        await b.send(b"some secret text")

    task = cocotb.start_soon(data())
    for _ in range(clocks):
        await RisingEdge(dut.clk)
    task.cancel()
    dut.s_data_valid.value = 0
    dut.m_data_ready.value = 0
    await b.stop()
    b.out.clear()
    assert b.slot() == key
    assert await b.xof(b"next", 16) == run(xof128(b"next", 16))


@cocotb.test(timeout_time=1, timeout_unit="sec")
@cocotb.parametrize(op=[ENC, DEC])
async def stop_in_the_tag(dut, op):
    """The slot has turned by a part, and must go on without the host."""
    b = await bench(dut, op)
    key = b.rng.randbytes(16)
    await b.fill(key)
    await b.command(op)
    await b.send(bytes(16))
    await b.beat(end=1)
    await b.beat(end=1)
    if op == ENC:
        await b.received(5)
    else:
        await b.send(bytes(5))
    assert b.slot() != key
    await b.stop()
    assert b.slot() == key


@cocotb.test(timeout_time=100, timeout_unit="sec")
async def official_xof128(dut):
    """Messages up to 32 bytes. Longer ones only repeat the same block."""
    b = await bench(dut)
    vectors = [v for v in official("LWC_XOF_KAT_128_512.txt") if len(v["Msg"]) <= 32]
    size = 64 if "SHARE" in os.environ else 16
    for v in share(vectors, [9]):
        assert await b.xof(v["Msg"], size) == v["MD"][:size]


@cocotb.test(timeout_time=100, timeout_unit="sec")
async def official_aead128(dut):
    b = await bench(dut)
    for v in share(official("LWC_AEAD_KAT_128_128.txt"), [600]):
        start, text, sealed = (v["Key"], v["Nonce"], v["AD"]), v["PT"], v["CT"]
        assert await b.aead(ENC, *start, text) == sealed
        assert await b.aead(DEC, *start, sealed[:-16], sealed[-16:]) == (text, 1)
