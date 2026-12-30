# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0

from hashlib import sha256

from model.ascon import run, xof128
from model.paddock import DATA, PARENT, derived_key, random_block, random_key


def test_every_part_of_the_message_counts():
    parent, ident = sha256(b"parent").digest()[:16], bytes(8)
    keys = {derived_key(parent, kind, i) for kind in (DATA, PARENT) for i in (ident, b"\1" + ident[1:])}
    other = bytearray(parent)
    other[15] ^= 0x80
    keys |= {derived_key(bytes(other), DATA, ident), random_key(bytes(64)), random_key(bytes(63) + b"\1")}
    assert len(keys) == 7 and all(len(k) == 16 for k in keys)


def test_random_block():
    """All 80 bytes count, and the first output is that of the shorter XOF."""
    fresh = sha256(b"a").digest() + sha256(b"b").digest() + bytes(16)
    blocks = {random_block(fresh[:i] + bytes([fresh[i] ^ 1]) + fresh[i + 1:]) for i in range(80)}
    assert len(blocks | {random_block(fresh)}) == 81 and all(len(b) == 32 for b in blocks)
    assert random_block(fresh)[:16] == run(xof128(fresh, 16))
