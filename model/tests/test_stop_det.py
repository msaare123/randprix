# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0

import numpy as np
import pytest

from model.stop_det import StopDet, false_stops

RACES = 100_000


def critical(laps_per_clock):
    """Lap times around a whole number of laps per clock, where samples repeat."""
    return 0.96 * 20 / laps_per_clock, 1.02 * 20 / laps_per_clock


@pytest.mark.parametrize("lap_ns", [critical(8), critical(4), critical(2), (2.2, 14.0)])
def test_a_running_counter_never_looks_stopped(lap_ns):
    assert false_stops(lap_ns, 3 * RACES, np.random.default_rng(1)) == 0


def test_why_not_fewer_bits_or_samples():
    rng = np.random.default_rng(2)
    assert false_stops(critical(8), RACES, rng, bits=4) > 50
    assert false_stops(critical(8), RACES, rng, equal=3) > 0
    assert false_stops(critical(8), 3 * RACES, rng, bits=14, equal=3) > 0


def test_equal_samples():
    block = StopDet()
    assert [block.clock(1, 37) for _ in range(7)] == [0, 0, 0, 0, 1, 1, 1]
    assert block.clock(1, 38) == 1 and block.clock(1, 38) == 0


def test_upper_bits_and_zero():
    """Bits above the lowest five are not seen, and 0 is a count like any other."""
    block = StopDet()
    assert [block.clock(1, 32 * i) for i in range(6)][-1] == 1


def test_samples_before_the_race_do_not_count():
    block = StopDet()
    for _ in range(20):
        assert block.clock(0, 0) == 0
    assert [block.clock(1, 0) for _ in range(5)] == [0, 0, 0, 0, 1]
