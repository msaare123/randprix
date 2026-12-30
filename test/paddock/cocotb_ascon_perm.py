# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""pd_ascon_perm against its Python reference and the official vectors. The modes
are the operation sequences of model/ascon.py, run on the RTL."""
import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly

from model.ascon import Core, Perm, Word, decrypt, encrypt, xof128
from model.tests.test_ascon import official


async def reset(dut):
    dut.rst_n.value = 0
    dut.s_perm_long.value = 0
    dut.s_perm_valid.value = 0
    dut.s_word_row.value = 0
    dut.s_word_load.value = 0
    dut.s_word_bit.value = 0
    dut.s_word_valid.value = 0
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    for _ in range(3):
        await FallingEdge(dut.clk)
    dut.rst_n.value = 1


async def settled(clk, ready):
    """The middle of the clock in which ready is 1. Gates may make it blink
    before that, so an edge alone means nothing."""
    await FallingEdge(clk)
    while not ready.value:
        await RisingEdge(ready)
        await FallingEdge(clk)


async def word_beats(dut, op, bits=range(64), pause=lambda: 0):
    old = 0
    for i in bits:
        for _ in range(pause()):
            await FallingEdge(dut.clk)
        dut.s_word_row.value = op.row
        dut.s_word_load.value = op.load
        dut.s_word_bit.value = op.data >> i & 1
        dut.s_word_valid.value = 1
        await settled(dut.clk, dut.s_word_ready)
        # Valid all through the clock in which the bit is taken
        old |= (int(dut.m_word_mixed.value) ^ op.data >> i & 1) << i
        await RisingEdge(dut.clk)
        # The next bit may come at once. Nonsense shows any use after the end
        dut.s_word_valid.value = 0
        dut.s_word_bit.value = random.getrandbits(1)
        dut.s_word_row.value = random.randrange(5)
        dut.s_word_load.value = random.getrandbits(1)
    return old


async def do(dut, op, **options):
    if isinstance(op, Word):
        return await word_beats(dut, op, **options)
    dut.s_perm_long.value = op.rounds == 12
    dut.s_perm_valid.value = 1
    await settled(dut.clk, dut.s_perm_ready)
    await RisingEdge(dut.clk)
    dut.s_perm_valid.value = 0
    dut.s_perm_long.value = random.getrandbits(1)
    await settled(dut.clk, dut.s_perm_ready)


async def run(dut, operations):
    answer = None
    try:
        while True:
            answer = await do(dut, operations.send(answer))
    except StopIteration as end:
        return end.value


async def rows(dut):
    return [await word_beats(dut, Word(row)) for row in range(5)]


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def same_as_the_model(dut):
    """Random operations, with pauses inside the words."""
    rng = random.Random(1)
    await reset(dut)
    model = Core()
    assert await rows(dut) == model.state
    for rounds in (12, 8, 8, 12):
        for _ in range(12):
            op = Word(rng.randrange(5), rng.getrandbits(64), rng.random() < 0.5)
            assert await do(dut, op, pause=lambda: rng.choice((0, 0, 0, 1, 7))) == model.do(op)
        await do(dut, Perm(rounds))
        model.do(Perm(rounds))
        assert await rows(dut) == model.state


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def permutation_waits_for_the_bit_and_goes_first(dut):
    await reset(dut)
    model = Core()
    op = Word(3, 0x0123_4567_89AB_CDEF)
    await word_beats(dut, op, range(63))

    # The last bit has started when the permutation is asked for
    dut.s_word_row.value = 3
    dut.s_word_load.value = 0
    dut.s_word_bit.value = op.data >> 63
    dut.s_word_valid.value = 1
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.s_perm_long.value = 0
    dut.s_perm_valid.value = 1
    while not dut.s_word_ready.value:
        assert not dut.s_perm_ready.value
        await FallingEdge(dut.clk)
    await RisingEdge(dut.clk)

    # Both wait now, and no bit is taken before the permutation is done
    dut.s_word_row.value = 1
    dut.s_word_bit.value = 1
    await FallingEdge(dut.clk)
    assert dut.s_perm_ready.value
    await RisingEdge(dut.clk)
    dut.s_perm_valid.value = 0
    await FallingEdge(dut.clk)
    while not dut.s_perm_ready.value:
        assert not dut.s_word_ready.value
        await FallingEdge(dut.clk)
    model.do(op)
    model.do(Perm(8))
    old = await word_beats(dut, Word(1, (1 << 64) - 1))
    assert old == model.do(Word(1, (1 << 64) - 1))
    assert await rows(dut) == model.state


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def zeros_erase_everything(dut):
    """Five rows, and row 5 for the delay lines. Every latch is 0 then."""
    await reset(dut)
    for row in range(5):
        await do(dut, Word(row, random.getrandbits(64), True))
    await do(dut, Perm(12))
    for row in (0, 1, 2, 3, 4, 5):
        await do(dut, Word(row, 0, True))
    await FallingEdge(dut.clk)
    for ring in [*(dut.g_row[i].row_inst for i in range(5)), *(dut.g_line[i].line_inst for i in range(2))]:
        assert int(ring.bits.value) == 0
        assert int(ring.spare.value) == 0


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def idle_core_stands_still(dut):
    """No gated clock runs while nothing is asked for."""
    await reset(dut)
    await do(dut, Word(0, 5, True))
    await do(dut, Perm(8))
    for _ in range(3):
        await FallingEdge(dut.clk)
    for _ in range(50):
        await RisingEdge(dut.clk)
        await ReadOnly()
        assert not dut.copy.value
        assert int(dut.move.value) == 0


def share(vectors, short):
    """The numbers in short, or with SHARE=1/6 every sixth from the second one on."""
    vectors = [*vectors]
    if "SHARE" not in os.environ:
        return [vectors[i] for i in short]
    first, step = map(int, os.environ["SHARE"].split("/"))
    return vectors[first::step]


@cocotb.test(timeout_time=100, timeout_unit="sec")
async def official_xof128(dut):
    """Messages up to 32 bytes. Longer ones only repeat the same block."""
    await reset(dut)
    vectors = [v for v in official("LWC_XOF_KAT_128_512.txt") if len(v["Msg"]) <= 32]
    size = 64 if "SHARE" in os.environ else 16
    for v in share(vectors, [9]):
        assert await run(dut, xof128(v["Msg"], size)) == v["MD"][:size]


@cocotb.test(timeout_time=100, timeout_unit="sec")
async def official_aead128(dut):
    """Vector 600 has 18 bytes of text and 6 of associated data."""
    await reset(dut)
    for v in share(official("LWC_AEAD_KAT_128_128.txt"), [600]):
        assert await run(dut, encrypt(v["Key"], v["Nonce"], v["AD"], v["PT"])) == v["CT"]
        assert await run(dut, decrypt(v["Key"], v["Nonce"], v["AD"], v["CT"])) == v["PT"]
