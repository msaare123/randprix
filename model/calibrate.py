# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Runs a whole calibration on a mock ring, for studies and tests."""
from model.stats import measure
from model.tuner import MEASURE, Tuner


def calibrate(racer, rng, tuner=None, trim=None):
    """Full search, or a quick one from trim. Returns (PASS or FAIL, trim, measurements)."""
    tuner = tuner or Tuner()
    tuner.start(trim, full=trim is None)
    verdict, count = MEASURE, 0
    while verdict == MEASURE:
        races = racer.race(racer.mismatch(*tuner.trim), 256, rng)
        verdict = tuner.decide(measure(races, stop_early=True))
        count += 1
    return verdict, tuner.trim, count
