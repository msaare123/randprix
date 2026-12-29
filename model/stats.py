# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Bit-exact reference for the RTL block `gp_stats`: measures 256 races of one racer.

  acc    sum of squared differences between consecutive races, shows the spread
  sum    sum of the lap counts, gives the average
  lead   races won with winner = 1, minus those with winner = 0
  tmo    races that timed out

acc, sum and tmo stop at a top value past every limit, so no decision depends on
more. The RTL may hold a higher acc or sum than the top, which means the same.

A timeout counts as one of the 256 races, but adds nothing to acc, sum or lead.
The next race then has no neighbour to compare with, so that difference is
skipped too.

  Stats     takes one race at a time, as the RTL does
  measure   the same result from whole arrays, for long simulations
"""
from dataclasses import dataclass

import numpy as np

from model.params import PARAMS

MEASURE = PARAMS["measure"]
RACES, DIFF_MAX, STOP_TMO = MEASURE["races"], MEASURE["diff_max"], MEASURE["stop_tmo"]
ACC_TOP, SUM_TOP, TMO_TOP = MEASURE["acc_top"], MEASURE["sum_top"], MEASURE["tmo_top"]


@dataclass(frozen=True)
class Result:
    """One finished measurement."""
    acc: int
    sum: int
    lead: int
    tmo: int
    races: int      # Less than 256 only after an early stop. For tests, not an output

    @property
    def winner(self):
        """The edge that has won most races. 0 after a tie."""
        return int(self.lead > 0)

    def limited(self):
        """The same result with the sums stopped at their top values."""
        return Result(min(self.acc, ACC_TOP), min(self.sum, SUM_TOP), self.lead,
                      min(self.tmo, TMO_TOP), self.races)


class Stats:
    def __init__(self):
        self.busy = False

    def start(self, skip=MEASURE["skip_select"], stop_early=False):
        """Clears everything and starts a measurement, also in the middle of another.

        skip        races to ignore first: 1 after a new selection, 4 after a trim change
        stop_early  end at 9 timeouts. Only for calibration, never for the spread check
        """
        self.busy = True
        self.skip, self.stop_early = skip, stop_early
        self.acc = self.sum = self.lead = self.tmo = self.races = 0
        self.last = None    # Lap count of the race before, if it can be compared

    def race(self, laps, winner, timeout):
        """One race result. Returns the Result with the last race, otherwise None."""
        if not self.busy:
            return None
        if self.skip:
            self.skip -= 1
            return None

        self.races += 1
        if timeout:
            self.tmo += 1
            self.last = None
        else:
            if self.last is not None:
                self.acc += min(abs(laps - self.last), DIFF_MAX) ** 2
            self.sum += laps
            self.lead += 1 if winner else -1
            self.last = laps

        if self.races == RACES or (self.stop_early and self.tmo == STOP_TMO):
            self.busy = False
            return Result(self.acc, self.sum, self.lead, self.tmo, self.races).limited()
        return None


def measure(races, stop_early=False):
    """Result of 256 races given as arrays (mock_ring.Races), without skipped races."""
    return totals(races, stop_early).limited()


def totals(races, stop_early=False):
    """The same without top values, as the host calculates it from LAP data."""
    laps, winner, timeout = races.laps, races.winner, races.timeout
    if len(laps) != RACES:
        raise ValueError(f"{len(laps)} races, expected {RACES}")
    n = RACES
    if stop_early and timeout.sum() >= STOP_TMO:
        n = int(np.flatnonzero(timeout)[STOP_TMO - 1]) + 1
        laps, winner, timeout = laps[:n], winner[:n], timeout[:n]
    ok = ~timeout
    diff = np.minimum(np.abs(np.diff(laps)), DIFF_MAX)[ok[1:] & ok[:-1]]
    return Result(int((diff ** 2).sum()), int(laps[ok].sum()), int(np.where(winner[ok], 1, -1).sum()),
                  int(timeout.sum()), n)
