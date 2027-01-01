# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
import pytest

from model.lap_timer import MARK_LAPS, LapTimer, lap_ps
from model.params import PARAMS


def race(timer, lap, laps=1000, clocks=400):
    """A race of `laps` laps of `lap` ps, and the clear after it."""
    for clock in range(clocks):
        done = min(int((clock + 1) * 20_000 / lap), laps)    # The first edge is one clock after start
        timer.step(1, done >> 9 & 1)
    for _ in range(8):
        timer.step(0, 0)


@pytest.mark.parametrize("corner", ["typical", "fast", "slow"])
def test_lap_time(corner):
    timer, lap = LapTimer(), PARAMS["ring"]["lap_ps"][corner]
    timer.step(0, 0)
    race(timer, lap)
    assert lap_ps(timer.clocks) == pytest.approx(lap, abs=20_000 / MARK_LAPS)


def test_short_race_changes_nothing():
    timer = LapTimer()
    timer.step(0, 0)
    race(timer, 4000)
    before = timer.clocks
    race(timer, 3000, laps=511)
    assert timer.clocks == before > 0
    race(timer, 3000)
    assert 0 < timer.clocks < before


def test_another_racer():
    """In the middle of a race, and with the old mark still on its way."""
    timer = LapTimer()
    timer.step(0, 0)
    race(timer, 4000)
    for clock in range(150):
        timer.step(1, clock > 110)
    timer.step(1, 1, clear=1)
    assert timer.clocks == 0
    for clock in range(300):
        timer.step(1, clock > 20)       # The new racer is in a race already
    assert timer.clocks == 0
    for _ in range(8):
        timer.step(0, 0)
    race(timer, 4000)
    assert timer.clocks == 104
