# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Bit-exact reference for the RTL block `gp_tuner`: searches a trim for one racer.

After every measurement the first rule that applies decides:

  1. accepted                         PASS
  2. same winner, or a new pattern    step the trim against the winner
  3. other winner, or no step left    next choice pattern, same steps
  4. all patterns used                FAIL
"""
from typing import NamedTuple

from model.limits import accepted
from model.params import PARAMS

TUNER, TRIM = PARAMS["tuner"], PARAMS["trim"]
STOP_TMO = PARAMS["measure"]["stop_tmo"]
MEASURE, PASS, FAIL = "MEASURE", "PASS", "FAIL"


class Trim(NamedTuple):
    coarse: int = 0     # -4 to 4
    medium: int = 0     # -3 to 3
    choice: int = 0     # 16 bits


class Tuner:
    def __init__(self, pol=0, min_laps=0):
        self.pol = pol                      # Trim direction bit in CTRL
        self.min_laps = min_laps            # MINLAPS register
        self.lfsr = TUNER["lfsr_seed"]

    def start(self, trim, full):
        """Starts a search. A quick one begins at the present trim, a full one at a new pattern."""
        self.trim = Trim(0, 0, self._next_pattern()) if full else trim
        self.patterns = 1
        self.last = None        # Winner of the last measurement with this pattern

    def decide(self, result):
        """One finished measurement. Returns PASS, FAIL, or MEASURE to go on with self.trim."""
        if accepted(result, self.min_laps):
            return PASS
        winner = result.winner ^ self.pol
        if self.last in (None, winner) and self._step(winner, result):
            self.last = winner
            return MEASURE
        if self.patterns == TUNER["patterns"]:
            return FAIL
        self.patterns += 1
        self.last = None
        self.trim = self.trim._replace(choice=self._next_pattern())
        return MEASURE

    def _next_pattern(self):
        self.lfsr = (self.lfsr >> 1) ^ (TUNER["lfsr_taps"] if self.lfsr & 1 else 0)
        return self.lfsr

    def _step(self, winner, result):
        """One step down if winner is 1, otherwise up. Returns False at the end of the range."""
        step = -1 if winner else 1
        coarse, medium = self.trim.coarse + step, self.trim.medium + step
        far = result.sum < TUNER["coarse_below_sum"] and result.tmo < STOP_TMO
        if far and abs(coarse) <= TRIM["coarse_max"]:
            self.trim = self.trim._replace(coarse=coarse)
        elif abs(medium) <= TRIM["medium_max"]:
            self.trim = self.trim._replace(medium=medium)
        else:
            return False
        return True
