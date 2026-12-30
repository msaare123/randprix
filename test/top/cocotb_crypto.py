# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Paddock, on the whole chip."""
import cocotb
from cocotb.triggers import Timer

from chip import ALARM_PIN, IRQ_G, IRQ_P, Chip, CryptoBus, irq_pins, irq_wait, quick_racer
from model.ascon import encrypt, run
from model.paddock import derived_key
from paddock_host import (ID_VALUE as PADDOCK_ID, ACTIVE, CAN_READ, CAN_WRITE, DATA, DEC, ENC, ID, KEY_HOST, KEY_RANDOM,
                          SLOT, STOP, STREAM, TAG_OK, ZERO, Paddock, Stopped, full)
from trng_regs import ID_VALUE, Mode, Reg


@cocotb.test(timeout_time=60, timeout_unit="ms")
async def paddock(dut):
    """Wrong without random bits, and with them a message with a fresh nonce. The
    generator goes on meanwhile. test/paddock tests the rest."""
    chip = Chip(dut)
    await chip.start(quick_racer(), address=2)
    bus = CryptoBus(chip)

    crypto = Paddock(bus)
    assert await bus.read(ID, 1) == [PADDOCK_ID] and await chip.read(Reg.ID) == [ID_VALUE]
    # No random bits yet, so no key
    await crypto.command(KEY_RANDOM)
    assert await crypto.idle() == 0
    await chip.calibrate()
    key = bytes(range(16))
    assert await crypto.key(key)
    # From here on with the IRQ pin. The one of the generator is another
    generator_irq = irq_pins(dut) & IRQ_G
    assert not irq_pins(dut) & IRQ_P
    crypto.irq = irq_wait(dut)
    nonce, sealed = await crypto.encrypt(b"", b"pit stop")
    assert sealed == run(encrypt(key, nonce, b"", b"pit stop")) and len(set(nonce)) > 8
    assert await crypto.key(key, slot=1, parent=True)
    assert irq_pins(dut) == generator_irq
    crypto.irq = None
    # The two devices take turns
    assert len(set(await chip.read(Reg.DATA, 16))) > 8
    assert await crypto.idle() == full(0) | full(1, True) and await bus.read(DATA, 2) == [0, 0]


@cocotb.test(timeout_time=60, timeout_unit="ms")
async def crypto_host_keys(dut):
    """Every command that needs no random bits, with the generator at rest."""
    chip = Chip(dut)
    await chip.start()
    bus = CryptoBus(chip)
    crypto = Paddock(bus)
    parent, ident, nonce = bytes(range(16)), b"lap00001", bytes(range(16, 32))
    assert await crypto.key(parent, 0, parent=True)
    for command in (ENC, DEC, KEY_HOST):                # Not with a parent key
        await crypto.command(command)
        assert await crypto.status() == full(0, True)
    assert await crypto.derive(ident, 1)
    key, ad, text = derived_key(parent, False, ident), b"box", b"seventeen letters"
    sealed = run(encrypt(key, nonce, ad, text))
    assert await crypto.decrypt(nonce, ad, sealed, 1) == text
    assert await crypto.status() == full(0, True) | full(1) | TAG_OK
    assert await crypto.decrypt(nonce, b"", sealed[:-1] + bytes([sealed[-1] ^ 0x80]), 1) is None
    # Stopped by the host, and by a byte too early
    await crypto.command(DEC | SLOT)
    assert await crypto.status() & ACTIVE
    await crypto.command(STOP)
    assert await crypto.idle() == full(0, True) | full(1)
    await crypto.command(DEC | SLOT)
    await crypto.until(CAN_WRITE)
    await bus.write(DATA, bytes(17))
    try:
        await crypto.until(CAN_WRITE)
    except Stopped:
        pass
    else:
        raise AssertionError("a byte too many did not stop the operation")
    await crypto.command(ZERO)
    assert await crypto.idle() == full(1)
    await crypto.command(ZERO | SLOT)
    assert await crypto.idle() == 0


@cocotb.test(timeout_time=60, timeout_unit="ms")
async def crypto_random_key(dut):
    """Nobody sees this key, but what it encrypts it also decrypts."""
    chip = Chip(dut)
    await chip.start(quick_racer())
    crypto = Paddock(CryptoBus(chip))
    await chip.calibrate()
    assert await crypto.key(None, 1)
    nonce, sealed = await crypto.encrypt(b"", b"pit stop", 1)
    await chip.write(Reg.CTRL, Mode.IDLE)      # DEC needs no random bits
    assert sealed[:8] != b"pit stop" and sealed != run(encrypt(bytes(16), nonce, b"", b"pit stop"))
    assert await crypto.decrypt(nonce, b"", sealed, 1) == b"pit stop"


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def crypto_stream(dut):
    """Both streams at once: conditioned bytes from Paddock, and the others from DATA of
    the generator. An alarm ends the first, and it does not come back by itself."""
    chip = Chip(dut)
    await chip.start(quick_racer())
    crypto = Paddock(CryptoBus(chip), irq_wait(dut))
    await chip.calibrate()
    key = bytes(range(16))
    assert await crypto.key(key)
    await crypto.start(KEY_RANDOM | STREAM)
    conditioned, plain = [], []
    for _ in range(5):                          # More than one block
        await crypto.until(CAN_READ)
        conditioned += await crypto.bus.read(DATA, 8)
        await Timer(300, "us")
        plain += await chip.read(Reg.DATA, 1)
    assert len(set(conditioned)) > 25 and len(set(plain)) > 2
    for ring in chip.racers:
        ring.noise_ps.value = ring.miss_laps.value = 0.0
    try:
        while True:
            await crypto.until(CAN_READ)
            await crypto.bus.read(DATA, 8)
    except Stopped:
        pass
    assert dut.uo_out.value[ALARM_PIN] == 1
    crypto.irq = None
    assert await crypto.status() == full(0) and await crypto.bus.read(DATA, 2) == [0, 0]
    nonce = bytes(range(16))
    assert await crypto.decrypt(nonce, b"", run(encrypt(key, nonce, b"", b"lap"))) == b"lap"


@cocotb.test(timeout_time=60, timeout_unit="ms")
async def crypto_broken_racers(dut):
    """The rings lose their noise while a key is made from them. No key comes out,
    the old one is gone too, and nothing random starts until they work again."""
    chip = Chip(dut)
    await chip.start(quick_racer())
    crypto = Paddock(CryptoBus(chip))
    await chip.calibrate()
    assert await crypto.key(bytes(range(16)), 0) and await crypto.key(bytes(16), 1)
    # One broken racer of two is no reason to stop: the other one is good
    *others, last = chip.racers
    for ring in others:
        ring.noise_ps.value = ring.miss_laps.value = 0.0
        while not (await chip.read(Reg.FAIL))[0]:
            await Timer(20, "us")
    assert dut.uo_out.value[ALARM_PIN] == 0
    await crypto.command(KEY_RANDOM)
    await Timer(300, "us")
    assert await crypto.status() == ACTIVE | full(1)
    last.noise_ps.value = last.miss_laps.value = 0.0
    assert await crypto.idle() == full(1) and dut.uo_out.value[ALARM_PIN] == 1
    # Now no key and no nonce, but the key from the host still decrypts
    assert not await crypto.key(None, 0)
    try:
        await crypto.encrypt(b"", b"lap", 1)
    except Stopped:
        pass
    else:
        raise AssertionError("a nonce from broken racers")
    nonce = bytes(range(16))
    assert await crypto.decrypt(nonce, b"", run(encrypt(bytes(16), nonce, b"", b"lap")), 1) == b"lap"
