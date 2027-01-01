# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
from model.byte_fifo import ByteFifo


def test_order_level_and_clear():
    fifo = ByteFifo()
    assert fifo.read() is None and fifo.level == 0
    for byte in range(16):
        assert not fifo.full
        fifo.push(byte)
    assert fifo.full and fifo.level == 16
    assert [fifo.read() for _ in range(3)] == [0, 1, 2] and fifo.level == 13
    fifo.push(99)
    assert [fifo.read() for _ in range(14)] == [*range(3, 16), 99]
    fifo.push(1)
    fifo.clear()
    assert fifo.read() is None
