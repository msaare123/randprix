# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Reference for the keys that Paddock makes, `pd_core`. Bytes are in the order
in which the core takes them.

The two messages have different lengths, 64 and 32 bytes, so a random key and a
derived one can never come from the same message. The type is part of the second,
so the same parent and id give another key for each type.
"""
from model.ascon import run, xof128

DATA, PARENT = 0, 1


def random_key(fresh):
    """512 bits from the racers."""
    assert len(fresh) == 64
    return run(xof128(fresh, 16))


def derived_key(parent, kind, ident):
    assert len(parent) == 16 and len(ident) == 8
    return run(xof128(bytes([0xFF * kind] * 8) + parent + ident, 16))
