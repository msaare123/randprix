# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Bit-exact reference for the RTL block `gp_trim_dec`: trim code to 30 select bits.

Each half of the ring gets 15 bits, half A in sel[14:0] and half B in sel[29:15]:

  [3:0]    coarse
  [6:4]    medium
  [14:7]   choice

A positive code always widens the gap, so coarse and medium push the same way.
The 3-input NAND of a coarse stage and the larger NAND of a medium stage have
opposite effects (spice/tests checks this). So the halves are swapped:

  coarse   positive selects stages in half A, negative in half B
  medium   positive selects stages in half B, negative in half A
"""
from model.params import PARAMS

TRIM = PARAMS["trim"]


def limit(code, end):
    """A code outside -end..end becomes the nearest end."""
    return max(-end, min(end, code))


def trim_dec(coarse, medium, choice):
    """coarse and medium are 4-bit signed, choice is 16 bits with half A in [7:0]."""
    coarse, medium = limit(coarse, TRIM["coarse_max"]), limit(medium, TRIM["medium_max"])

    def half(c, m, bits):
        return (1 << max(c, 0)) - 1 | ((1 << max(m, 0)) - 1) << 4 | bits << 7

    return half(coarse, -medium, choice & 0xFF) | half(-coarse, medium, choice >> 8) << 15
