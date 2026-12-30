# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""The driver of Paddock as a host would write it. `bus` gives it two
functions, write(register, data) and read(register, count). `irq`, if there is
one, waits until the IRQ pin is low. Without it the driver polls STATUS."""
ADDRESS = 0x2C          # The address pins give the two lowest bits
ID_VALUE = 0xE8
CMD, STATUS, DATA, ID = range(4)
STOP, ZERO, END, DERIVE, KEY_RANDOM, KEY_HOST, ENC, DEC = range(8)
SLOT, PARENT, IRQ, STREAM = 8, 16, 32, 64       # Added to a command
ACTIVE, TAG_OK, CAN_READ, CAN_WRITE = (1 << i for i in range(4))


def full(slot, parent=False):
    """Bits of STATUS for a slot with a key."""
    return (0x50 if parent else 0x10) << slot


class Stopped(Exception):
    """The chip has ended the operation by itself."""


class Paddock:
    def __init__(self, bus, irq=None):
        self.bus, self.irq = bus, irq

    async def status(self):
        return (await self.bus.read(STATUS, 1))[0]

    async def command(self, code):
        await self.bus.write(CMD, [code])

    async def start(self, code):
        await self.command(code | IRQ if self.irq else code)

    async def wait(self):
        """STATUS, as soon as the chip has something for the host."""
        if self.irq:
            await self.irq()
        return await self.status()

    async def until(self, flag):
        while not (status := await self.wait()) & flag:
            if not status & ACTIVE:
                raise Stopped
        return status

    async def idle(self):
        while (status := await self.wait()) & ACTIVE:
            pass
        return status

    async def key(self, key=None, slot=0, parent=False):
        """From the host, or from the random number generator without one."""
        if key is not None and len(key) != 16:
            raise ValueError("a key has 16 bytes")
        options = SLOT * slot | PARENT * parent
        if key is None:
            await self.start(KEY_RANDOM | options)
        else:
            await self.start(KEY_HOST | options)
            await self.until(CAN_WRITE)
            await self.bus.write(DATA, key)
        return await self.idle() & full(slot, parent) == full(slot, parent)

    async def derive(self, ident, slot=1, parent=False):
        """A new key in this slot, from the parent key in the other one."""
        if len(ident) != 8:
            raise ValueError("an id has 8 bytes")
        await self.start(DERIVE | SLOT * slot | PARENT * parent)
        await self.until(CAN_WRITE)
        await self.bus.write(DATA, ident)
        return await self.idle() & full(slot, parent) == full(slot, parent)

    async def random(self, count):
        """Conditioned random bytes. Slots and keys stay as they are."""
        await self.start(KEY_RANDOM | STREAM)
        out = []
        while len(out) < count:
            await self.until(CAN_READ)
            out += await self.bus.read(DATA, min(8, count - len(out)))
        await self.until(CAN_READ)      # If it stopped in the last read, that gave zeros
        await self.command(STOP)
        await self.idle()
        return bytes(out)

    async def ad(self, data):
        for i in range(0, len(data), 16):
            await self.until(CAN_WRITE)
            await self.bus.write(DATA, data[i:i + 16])
        await self.until(CAN_WRITE)
        await self.command(END)

    async def text(self, data):
        """The keystream comes first, and the XOR is made here."""
        out = b""
        for i in range(0, len(data), 16):
            block = data[i:i + 16]
            await self.until(CAN_READ)
            stream = await self.bus.read(DATA, len(block))
            await self.until(CAN_WRITE)
            await self.bus.write(DATA, block)
            out += bytes(a ^ b for a, b in zip(stream, block))
        await self.until(CAN_WRITE)
        await self.command(END)
        return out

    async def encrypt(self, ad, text, slot=0):
        """(nonce, sealed text). The chip makes the nonce."""
        await self.start(ENC | SLOT * slot)
        nonce = []
        for _ in range(16):
            await self.until(CAN_READ)
            nonce += await self.bus.read(DATA, 1)
        await self.ad(ad)
        out = await self.text(text)
        await self.until(CAN_READ)
        tag = bytes(await self.bus.read(DATA, 16))
        await self.idle()
        return bytes(nonce), out + tag

    async def decrypt(self, nonce, ad, sealed, slot=0):
        """The text, or None if the tag is wrong or something is missing."""
        if len(nonce) != 16 or len(sealed) < 16:
            return None
        await self.start(DEC | SLOT * slot)
        await self.until(CAN_WRITE)
        await self.bus.write(DATA, nonce)
        await self.ad(ad)
        text = await self.text(sealed[:-16])
        await self.until(CAN_WRITE)
        await self.bus.write(DATA, sealed[-16:])
        return text if await self.idle() & TAG_OK else None
