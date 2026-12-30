# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Reference for the keys and the conditioned bytes that Paddock makes, `pd_core`. Bytes are in the order
in which the core takes them.

The messages have different lengths, 64, 32 and 80 bytes, so no two of these
functions can ever have the same one. The type is part of the message of a derived key,
so the same parent and id give another key for each type.
"""
from model.ascon import run, xof128

DATA, PARENT = 0, 1


def random_key(fresh):
    """512 bits from the racers."""
    assert len(fresh) == 64
    return run(xof128(fresh, 16))


def random_block(fresh):
    """640 bits from the racers, conditioned for the host."""
    assert len(fresh) == 80
    return run(xof128(fresh, 32))


def derived_key(parent, kind, ident):
    assert len(parent) == 16 and len(ident) == 8
    return run(xof128(bytes([0xFF * kind] * 8) + parent + ident, 16))
