# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Bit-exact reference for the RTL blocks `pd_ascon_perm` and
`pd_ascon`: Ascon-AEAD128 and Ascon-XOF128.

`pd_ascon_perm` knows only two operations. Everything else in NIST SP 800-232 is a
sequence of them, made here by `xof128`, `encrypt` and `decrypt`:

  Perm(rounds)            the last 8 or all 12 rounds
  Word(row, data, load)   goes over the 64 bits of one row, bit 0 first. It
                          returns the old bits, and XORs or loads new ones

These functions are generators of operations, so the same sequence runs on the
model (`run`) and on `pd_ascon_perm`. In `pd_ascon` the hardware makes the
sequence itself. Bytes are loaded with the first byte in the lowest bits, as in
the standard.
"""
from typing import NamedTuple

MASK = (1 << 64) - 1
ROTATIONS = ((19, 28), (61, 39), (1, 6), (10, 17), (7, 41))
IV_AEAD128 = 0x00001000808C0001
IV_XOF128 = 0x0000080000CC0003
DOMAIN = 1 << 63        # Separates associated data from text, in row 4


class Perm(NamedTuple):
    rounds: int


class Word(NamedTuple):
    row: int
    data: int = 0
    load: bool = False


def rotate(x, n):
    return (x >> n | x << 64 - n) & MASK


def substitute(x):
    """The 5-bit S-box on all 64 columns at once."""
    x0, x1, x2, x3, x4 = x
    x0, x2, x4 = x0 ^ x4, x2 ^ x1, x4 ^ x3
    y = [a ^ (~b & MASK & c) for a, b, c in ((x0, x1, x2), (x1, x2, x3), (x2, x3, x4), (x3, x4, x0), (x4, x0, x1))]
    return [y[0] ^ y[4], y[1] ^ y[0], ~y[2] & MASK, y[3] ^ y[2], y[4]]


def one_round(x, index):
    """index 0 to 11. Eight rounds use the last eight."""
    x = [*x]
    x[2] ^= (15 - index) << 4 | index
    return [v ^ rotate(v, a) ^ rotate(v, b) for v, (a, b) in zip(substitute(x), ROTATIONS)]


class Core:
    def __init__(self):
        self.state = [0] * 5

    def do(self, op):
        if isinstance(op, Perm):
            assert op.rounds in (8, 12)
            for index in range(12 - op.rounds, 12):
                self.state = one_round(self.state, index)
            return None
        old = self.state[op.row]
        self.state[op.row] = op.data ^ (0 if op.load else old)
        return old


def run(operations, core=None):
    """Runs a sequence on the model and returns its result."""
    core, answer = core or Core(), None
    try:
        while True:
            answer = core.do(operations.send(answer))
    except StopIteration as end:
        return end.value


def words(data):
    return [int.from_bytes(data[i:i + 8], "little") for i in range(0, len(data), 8)]


def blocks(data, size):
    """Full blocks, then the rest with a 1 bit behind it. The rest may be empty."""
    full = len(data) // size * size
    return [data[i:i + size] for i in range(0, full, size)], data[full:]


def pad(rest, size):
    return rest + b"\x01" + bytes(size - len(rest) - 1)


def start(rows):
    for row, value in enumerate(rows):
        yield Word(row, value, True)
    yield Perm(12)


def xof128(message, length):
    yield from start([IV_XOF128, 0, 0, 0, 0])
    full, rest = blocks(message, 8)
    for block in [*full, pad(rest, 8)]:
        yield Word(0, *words(block))
        yield Perm(12)
    out = b""
    while True:
        out += (yield Word(0)).to_bytes(8, "little")
        if len(out) >= length:
            return out[:length]
        yield Perm(12)


def begin_aead(key, nonce, ad):
    yield from start([IV_AEAD128, *words(key), *words(nonce)])
    yield from add_key(key, 3)
    if ad:
        full, rest = blocks(ad, 16)
        for block in [*full, pad(rest, 16)]:
            for row, word in enumerate(words(block)):
                yield Word(row, word)
            yield Perm(8)
    yield Word(4, DOMAIN)


def add_key(key, row):
    """XORs the key into two rows and returns what they held, XORed with the key."""
    out = b""
    for i, word in enumerate(words(key)):
        out += ((yield Word(row + i, word)) ^ word).to_bytes(8, "little")
    return out


def end_aead(key):
    yield from add_key(key, 2)
    yield Perm(12)
    return (yield from add_key(key, 3))


def encrypt(key, nonce, ad, text):
    """Ascon-AEAD128: the ciphertext with the 16-byte tag behind it."""
    yield from begin_aead(key, nonce, ad)
    full, rest = blocks(text, 16)
    out = b""
    for i, block in enumerate([*full, pad(rest, 16)]):
        if i:
            yield Perm(8)
        for row, word in enumerate(words(block)):
            out += ((yield Word(row, word)) ^ word).to_bytes(8, "little")
    return out[:len(text)] + (yield from end_aead(key))


def decrypt(key, nonce, ad, sealed):
    """The text, or None if the tag is wrong."""
    yield from begin_aead(key, nonce, ad)
    full, rest = blocks(sealed[:-16], 16)
    out = b""
    for block in full:
        for row, word in enumerate(words(block)):
            out += ((yield Word(row, word, True)) ^ word).to_bytes(8, "little")
        yield Perm(8)

    # The last block: the keystream first, then the text and its padding go in
    stream = b""
    for row in (0, 1):
        stream += (yield Word(row)).to_bytes(8, "little")
    last = bytes(a ^ b for a, b in zip(stream, rest))
    for row, word in enumerate(words(pad(last, 16))):
        yield Word(row, word)
    tag = yield from end_aead(key)
    return out + last if tag == sealed[-16:] else None
