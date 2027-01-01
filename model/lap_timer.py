# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Bit-exact reference for the RTL block `gp_lap_timer`: clocks until lap 512.

step() is one clock, with the inputs as they are before its edge. `mark` is bit 9
of the lap counter. It comes through two flops, so it is seen two clocks later.
"""
from model.params import PARAMS

MARK_LAPS, TOP = 512, 255


def lap_ps(clocks):
    """The lap time that a host calculates."""
    return (clocks - 1.5) * PARAMS["clock_ns"] * 1000 / MARK_LAPS


class LapTimer:
    def __init__(self):
        self.sync = [0, 0]
        self.armed = self.count = self.clocks = 0

    def step(self, start, mark, clear=0):
        seen = self.sync[1]
        self.sync = [mark, self.sync[0]]
        if clear:
            self.armed = self.count = self.clocks = 0
        elif not start:
            self.armed, self.count = int(not seen), 0   # Not with the mark of another race
        elif self.armed and seen:
            self.clocks, self.armed = self.count, 0
        elif self.armed and self.count == TOP:
            self.armed = 0
        elif self.armed:
            self.count += 1
