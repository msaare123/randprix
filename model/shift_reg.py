# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Bit-exact reference for the RTL block `gp_shift_reg`: the 8 newest bits for I2C.

  push    every new bit goes in and pushes out the oldest one, always
  valid   8 bits have arrived since the last read
  read    takes the whole byte, and the count starts again from 0

The register never makes the stream wait. The oldest bit is the top bit of the
byte. A read and a new bit in the same clock: the read comes first.
"""


class ShiftReg:
    def __init__(self):
        self.bits = [0] * 8     # Oldest first
        self.count = 0          # Bits since the last read, stops at 8

    @property
    def valid(self):
        return self.count == 8

    def push(self, bit):
        self.bits = self.bits[1:] + [bit]
        self.count = min(self.count + 1, 8)

    def read(self):
        """The 8 bits, oldest first. None if no byte is valid: I2C then sends
        0x00 and sets underflow."""
        if not self.valid:
            return None
        self.count = 0
        return self.bits

    def clear(self):
        """Alarm or mode change. A byte that has been read is not affected."""
        self.count = 0
