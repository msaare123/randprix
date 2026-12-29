# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Bit-exact reference for the RTL block `gp_stop_det`, and the proof of its rule.

A running lap counter is not synchronous to clk. Its bits change one after
another, so a sample taken meanwhile can show a count that never was. When a
whole number of laps fits in a clock, such samples can even repeat.

  StopDet       the block, clock by clock
  false_stops   how often a running counter would look stopped
"""
from collections import deque

import numpy as np

from model.params import PARAMS

BITS, EQUAL = PARAMS["stop"]["bits"], PARAMS["stop"]["equal"]


class StopDet:
    """Stopped when this many samples in a row are equal, all from within the race."""

    def __init__(self, bits=BITS, equal=EQUAL):
        self.mask, self.equal = (1 << bits) - 1, equal
        self.samples = deque([(0, 0)] * (equal + 1), equal + 1)

    def clock(self, start, laps):
        """One clock with these inputs. Returns `stopped` after it."""
        self.samples.append((start, laps & self.mask))
        # The newest sample is still in the first register, so it does not count yet
        used = list(self.samples)[:-1]
        return int(used[0][0] == 1 and used.count(used[0]) == self.equal)


def false_stops(lap_ns, races, rng, bits=BITS, equal=EQUAL, clocks=30):
    """Races in which a counter that never stops looks stopped.

    lap_ns  lowest and highest lap time. Each race also has its own phase, delay
            from bit to bit (0.05 to 0.4 ns) and wire delays (up to 0.2 ns)
    """
    lap = rng.uniform(*lap_ns, races)
    first = rng.uniform(0.5, 1.5, races) * lap
    ripple = rng.uniform(0.05, 0.4, races)
    count = np.zeros((races, clocks), dtype=np.int32)
    for bit in range(bits):
        delay = first + (bit + 1) * ripple + rng.uniform(-0.2, 0.2, races)
        for clock in range(clocks):
            # The first sample of the race is one clock after start
            time = (clock + 1) * PARAMS["clock_ns"] - delay - rng.uniform(-0.05, 0.05, races)
            laps = np.where(time < 0, 0, np.floor(time / lap).astype(np.int32) + 1)
            count[:, clock] |= (laps >> bit & 1) << bit
    same = count[:, 1:] == count[:, :-1]
    run = np.lib.stride_tricks.sliding_window_view(same, equal - 1, axis=1).all(axis=2)
    return int(run.any(axis=1).sum())
