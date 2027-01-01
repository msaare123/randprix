# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Bit-exact reference for the RTL block `gp_byte_fifo`: 16 random bytes for I2C.

  push    a byte from the shift register, only while there is room
  read    the oldest byte, which frees its place in the same clock
"""
from collections import deque

DEPTH = 16


class ByteFifo:
    def __init__(self):
        self.bytes = deque()

    @property
    def level(self):
        return len(self.bytes)

    @property
    def full(self):
        return self.level == DEPTH

    def push(self, byte):
        assert not self.full
        self.bytes.append(byte)

    def read(self):
        """None if it is empty: I2C then sends 0x00 and sets underflow."""
        return self.bytes.popleft() if self.bytes else None

    def clear(self):
        self.bytes.clear()
