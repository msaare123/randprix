# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Bit-exact reference for the RTL block `gp_health_gate`, one per racer and one for the output.

The gate passes the racer's bits only while the racer has proved healthy:

  CLOSED    after reset, during a calibration, and after any failure
  TESTING   the calibration has passed; 1024 clean bits are still needed
  OPEN      bits go through, and every one is still tested

A race that times out has no bit, but counts as one more repeat of the last one.
So a racer that only times out fails as well, and nobody waits for it for ever.

The tests run only while TESTING or OPEN. During the search a badly trimmed
racer repeats its bits, which is expected and must not count as a failure.

A racer is healthy from the first time its gate opens until a failure. A new
calibration alone does not change that. The alarm counts the healthy racers.

The one for the output tests the combined bits. If it fails, every usable racer fails.
"""
from model.limits import past
from model.params import PARAMS

HEALTH = PARAMS["health"]
CLOSED, TESTING, OPEN = "CLOSED", "TESTING", "OPEN"
FAILED = "FAILED"       # Only in HealthGate.status


class HealthGate:
    def __init__(self, min_laps=0):
        self.min_laps = min_laps        # MINLAPS register
        self.last = self.before = 0     # Previous bit, and the one before it
        self.state = CLOSED
        self.healthy = False
        self.tune_fail = False
        self.health_fail = False        # FAIL register, [3:0]
        self.spread_warning = False     # SPREAD register, [3:0]
        self.spread_fail = False        # SPREAD register, [7:4]
        self._restart()

    @property
    def status(self):
        """What cal_ctrl sees: FAILED is a gate that was closed by a failure, until a verdict."""
        return FAILED if (self.health_fail or self.spread_fail) and not self.tune_fail else self.state

    def _restart(self):
        self.repeats = 0        # How many times in a row the last bit has come
        self.position = 0       # Bits so far in the window
        self.first = None       # First bit of the window
        self.count = 0          # How often it has come in the window
        self.same = 0           # Bits of the window that are equal to the one two before
        self.warnings = self.fails = 0      # Spread results past the limit in a row

    def calibrate(self):
        """A calibration starts. The flags stay until it passes."""
        self.state = CLOSED

    def passed(self):
        """A calibration has passed."""
        self.state = TESTING
        self.health_fail = self.tune_fail = self.spread_warning = self.spread_fail = False
        self._restart()

    def rejected(self):
        """A calibration has failed."""
        self.healthy, self.tune_fail = False, True

    def _fail(self):
        self.health_fail, self.healthy = True, False
        self.state = CLOSED

    def output_failed(self):
        """The test of the combined bits has failed."""
        if self.state == OPEN:
            self._fail()

    def timeout(self):
        """A race without a bit."""
        if self.state != CLOSED:
            self.repeats += 1
            if self.repeats >= HEALTH["repeat_max"]:
                self._fail()

    def bit(self, bit):
        """One raw bit. Returns True if the gate lets it through."""
        if self.state == CLOSED:
            return False

        self.repeats = self.repeats + 1 if bit == self.last else 1
        if self.position == 0:
            self.first, self.count, self.same = bit, 0, 0
        self.count += bit == self.first
        self.same += bit == self.before
        self.last, self.before = bit, self.last
        self.position = (self.position + 1) % HEALTH["window"]

        pattern = self.position == 0 and max(self.same, HEALTH["window"] - self.same) >= HEALTH["proportion_max"]
        # The bit that completes a failure is already stopped
        if self.repeats >= HEALTH["repeat_max"] or self.count >= HEALTH["proportion_max"] or pattern:
            self._fail()
            return False
        if self.state == TESTING:
            # The last clean bit opens the gate, the next one is the first to pass
            if self.position == 0:
                self.state, self.healthy = OPEN, True
            return False
        return True

    def spread(self, result):
        """One result of the running spread check. Only open racers are checked."""
        if self.state != OPEN:
            return
        self.warnings = self.warnings + 1 if past(result, "warning", self.min_laps) else 0
        self.fails = self.fails + 1 if past(result, "fail", self.min_laps) else 0
        if self.fails >= HEALTH["strikes"]:
            self.spread_fail, self.healthy = True, False
            self.state = CLOSED
        elif self.warnings >= HEALTH["strikes"]:
            self.spread_warning = True      # Stays set; the racer still streams
