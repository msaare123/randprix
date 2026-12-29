# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0

from hashlib import sha256

from model.paddock import DATA, PARENT, derived_key, random_key


def test_every_part_of_the_message_counts():
    parent, ident = sha256(b"parent").digest()[:16], bytes(8)
    keys = {derived_key(parent, kind, i) for kind in (DATA, PARENT) for i in (ident, b"\1" + ident[1:])}
    other = bytearray(parent)
    other[15] ^= 0x80
    keys |= {derived_key(bytes(other), DATA, ident), random_key(bytes(64)), random_key(bytes(63) + b"\1")}
    assert len(keys) == 7 and all(len(k) == 16 for k in keys)
