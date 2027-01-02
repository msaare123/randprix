# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Bit-exact reference for the RTL block `gp_cal_ctrl`: which racer is calibrated, and when.

One racer at a time goes through these states:

  IDLE     the next racer is chosen
  ASK      its gate closes, and the tuner is asked for a search
  SEARCH   the tuner works

After a search that has passed, the health gate tests the racer by itself, and the next
racer can start. Only one whose gate is open waits for the end of such tests, so that
never two working racers are out at once.

Who comes first: CAL requests, then the racers that an inhibit pause stopped, then
failed racers. The last two only with AUTO_CAL. Their search is a quick one, and
a full one if that fails. Only a failed racer uses one of its attempts, and only the
first of them starts with the quick search.

A racer that is switched off waits, also in the middle of its calibration, which
starts again later. An inhibit pause with AUTO_CAL does the same, and also ends the tests.
A racer in manual mode is skipped.
"""
from dataclasses import dataclass

from model.health_gate import FAILED, OPEN, TESTING

ATTEMPTS = 3
IDLE, ASK, SEARCH = "IDLE", "ASK", "SEARCH"


@dataclass
class Inputs:
    """One clock. The lists have one element per racer."""
    enable: list
    manual: list
    gate: list              # HealthGate.status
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
    run: int                # The rings must run, in every mode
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
        failed = [x.auto_cal and x.gate[r] == FAILED and not x.manual[r] and self.attempts[r] < ATTEMPTS for r in range(n)]
        working = self.state != IDLE
        testing = [x.gate[r] == TESTING and not x.manual[r] for r in range(n)]
        tests = any(testing[r] and x.enable[r] for r in range(n))
        put_back = working and (pause or not x.enable[i]) and not x.manual[i] and not locking
        abort = working and bool(locking or pause or x.manual[i] or not x.enable[i])

        out = Outputs(self.state, i, int(working or tests), int(abort), self.full,
                      close=[int(bool(locking or (pause and not x.manual[r])
                                      or (self.state == ASK and i == r))) for r in range(n)],
                      busy=[int(bool(self.wanted[r] or self.again[r] or failed[r]
                                     or testing[r] or (working and i == r))) for r in range(n)],
                      accept=[None] * n)

        chosen = None
        if self.state == IDLE and not x.inhibit and not locking:
            for group in (self.wanted, self.again, failed):
                ready = [r for r in range(n) if group[r] and x.enable[r] and not x.manual[r]]
                if ready:
                    if x.gate[ready[0]] == OPEN and tests:
                        break
                    chosen = ready[0]
                    self.racer, self.state = chosen, ASK
                    self.auto = int(group is not self.wanted)
                    self.full = (self.wanted_full[chosen] if group is self.wanted else
                                 int(group is failed and self.attempts[chosen] > 0))
                    self.attempts[chosen] += group is failed
                    break
        elif abort:
            self.state = IDLE
        elif self.state == ASK:
            if x.taken:
                self.state = SEARCH
        elif self.state == SEARCH and x.verdict is not None:
            if x.verdict:
                self.state, out.accept[i] = IDLE, 1
            elif self.auto and not self.full:
                self.state, self.full = ASK, 1
            else:
                self.state, out.accept[i] = IDLE, 0

        for r in range(n):
            back = put_back and r == i
            keep = not (locking or r == chosen or x.manual[r])
            self.wanted[r] = int(bool(r in x.request
                                      or (keep and (self.wanted[r] or (back and not self.auto)))))
            self.again[r] = int(bool(keep and (self.again[r] or (back and self.auto)
                                               or (pause and x.gate[r] in (TESTING, OPEN)))))
            if r in x.request:
                self.wanted_full[r], self.attempts[r] = x.full, 0
        return out
