# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Bit-exact reference for the RTL block `gp_cal_ctrl`: which racer is calibrated, and when.

One racer at a time goes through these states:

  IDLE     the next racer is chosen
  ASK      its gate closes, and the tuner is asked for a search
  SEARCH   the tuner works
  OPENING  the search has passed. Waits for the gate to open or for a health failure

Who comes first: CAL requests, then the racers that an inhibit pause stopped, then
failed racers. The last two only with AUTO_CAL. Their search is a quick one, and
a full one if that fails. Only a failed racer uses one of its attempts.

A racer that is switched off waits, also in the middle of its calibration, which
starts again later. The same goes for an inhibit pause with AUTO_CAL. A racer in
manual mode is skipped.
"""
from dataclasses import dataclass

ATTEMPTS = 3
IDLE, ASK, SEARCH, OPENING = "IDLE", "ASK", "SEARCH", "OPENING"


@dataclass
class Inputs:
    """One clock. The lists have one element per racer."""
    enable: list
    manual: list
    is_open: list
    health_fail: list
    spread_fail: list
    tune_fail: list
    auto_cal: int = 0
    lock: int = 0
    inhibit: int = 0
    request: tuple = ()     # Racers written to CAL in this clock
    full: int = 0
    taken: int = 0          # The tuner takes the search
    verdict: int = None     # 1 passed, 0 failed, None: the tuner is not done


@dataclass
class Outputs:
    state: str
    racer: int
    abort: int              # The tuner must stop
    full: int
    close: list
    busy: list              # The CAL register
    accept: list            # Verdict for each gate: 1, 0 or None


class CalCtrl:
    def __init__(self, n):
        self.n = n
        self.state, self.racer, self.full, self.auto = IDLE, 0, 0, 0
        self.wanted = [0] * n           # By CAL
        self.wanted_full = [0] * n
        self.again = [0] * n            # After an inhibit pause
        self.attempts = [0] * n
        self.last_lock = 0

    def step(self, x):
        """One clock. The outputs are those before its edge."""
        n, i = self.n, self.racer
        locking = x.lock and not self.last_lock
        self.last_lock = x.lock
        pause = x.inhibit and x.auto_cal
        failed = [x.auto_cal and (x.health_fail[r] or x.spread_fail[r]) and not x.tune_fail[r]
                  and not x.manual[r] and self.attempts[r] < ATTEMPTS for r in range(n)]
        working = self.state != IDLE
        put_back = working and (pause or not x.enable[i]) and not x.manual[i] and not locking
        abort = working and bool(locking or pause or x.manual[i] or not x.enable[i])

        out = Outputs(self.state, i, int(abort), self.full,
                      close=[int(bool(locking or (pause and not x.manual[r])
                                      or (self.state == ASK and i == r))) for r in range(n)],
                      busy=[int(bool(self.wanted[r] or self.again[r] or failed[r]
                                     or (working and i == r))) for r in range(n)],
                      accept=[None] * n)

        chosen = None
        if self.state == IDLE and not x.inhibit and not locking:
            for group in (self.wanted, self.again, failed):
                ready = [r for r in range(n) if group[r] and x.enable[r] and not x.manual[r]]
                if ready:
                    chosen = ready[0]
                    self.racer, self.state = chosen, ASK
                    self.auto = int(group is not self.wanted)
                    self.full = 0 if self.auto else self.wanted_full[chosen]
                    self.attempts[chosen] += group is failed
                    break
        elif abort:
            self.state = IDLE
        elif self.state == ASK:
            if x.taken:
                self.state = SEARCH
        elif self.state == SEARCH and x.verdict is not None:
            if x.verdict:
                self.state, out.accept[i] = OPENING, 1
            elif self.auto and not self.full:
                self.state, self.full = ASK, 1
            else:
                self.state, out.accept[i] = IDLE, 0
        elif self.state == OPENING and (x.is_open[i] or x.health_fail[i]):
            self.state = IDLE

        for r in range(n):
            back = put_back and r == i
            keep = not (locking or r == chosen or x.manual[r])
            self.wanted[r] = int(bool(r in x.request
                                      or (keep and (self.wanted[r] or (back and not self.auto)))))
            self.again[r] = int(bool(keep and (self.again[r] or (back and self.auto)
                                               or (pause and x.is_open[r]))))
            if r in x.request:
                self.wanted_full[r], self.attempts[r] = x.full, 0
        return out
