# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Quick SPICE set, under a minute. Run spice/setup.sh once before.

All simulations run in parallel first, then each test looks at its own.
"""
import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

from spice.limits import within
from spice.ring import Ring, crossings, drift, gaps, simulate

# A short race: a head start, and the strongest trim to finish it
ENDING = dict(laps=9, counter_bits=4, save=("winner", "q0", "q1", "q2", "q3"))
RINGS = {
    "matched": Ring(),
    "no_dummies": Ring(dummies=False),
    "sf": Ring(corner="sf"),
    "sf_unequal": Ring(corner="sf", dummy_ff=0),
    "coarse": Ring(coarse=1),
    "medium": Ring(medium=1),
    "both": Ring(coarse=-1, medium=-1),
    "racer": Ring(seed=1),
    "racer_again": Ring(seed=1),
    "racer_coarse": Ring(seed=1, coarse=1),
    "other_racer": Ring(seed=2),
    "end_wide": Ring(coarse=4, medium=3, skew_ps=1300, **ENDING),
    "end_closed": Ring(coarse=-4, medium=-3, skew_ps=-1300, **ENDING),
}


def workers():
    return max(1, (os.cpu_count() or 2) - 2)


@pytest.fixture(scope="session")
def runs():
    def one(name):
        ring = RINGS[name]
        return simulate(ring) if name.startswith("end") else drift(ring)
    # The longest ones first, so none is left alone at the end
    names = sorted(RINGS, key=lambda n: -RINGS[n].laps)
    with ThreadPoolExecutor(workers()) as pool:
        return dict(zip(names, pool.map(one, names)))


def test_lap_time(runs):
    assert within("quick", "lap_ps", runs["matched"][1])


def test_matched_ring_does_not_drift(runs):
    assert within("quick", "matched", runs["matched"][0])


def test_ring_without_dummies_is_rejected(runs):
    # Proves that the limit notices a broken ring
    assert not within("quick", "matched", runs["no_dummies"][0])


def test_winner_inverters_need_equal_loads(runs):
    # The sf corner shows a difference best, 0.7 ps per lap
    assert within("quick", "matched", runs["sf"][0])
    assert not within("quick", "matched", runs["sf_unequal"][0])


@pytest.mark.parametrize("step", ["coarse", "medium"])
def test_positive_step_widens_the_gap(runs, step):
    assert within("quick", step, runs[step][0] - runs["matched"][0])


def test_steps_add_up_and_are_symmetric(runs):
    total = runs["both"][0] + runs["coarse"][0] + runs["medium"][0] - 3 * runs["matched"][0]
    assert within("quick", "additive", total)


def test_mismatch_belongs_to_the_racer(runs):
    # The same seed is the same racer, also at another trim setting
    assert runs["racer"] == runs["racer_again"]
    assert within("quick", "coarse", runs["racer_coarse"][0] - runs["racer"][0])
    assert abs(runs["racer"][0] - runs["other_racer"][0]) > 1
    assert abs(runs["racer"][0]) > 1


@pytest.mark.parametrize("name, winner", [("end_wide", 1), ("end_closed", 0)])
def test_race_ends_and_is_counted(runs, name, winner):
    ring, wave = RINGS[name], runs[name]
    half = ring.vdd / 2
    assert int(wave[-1, 2] > half) == winner
    # Still for the last two laps
    rise, fall = crossings(wave, 1, half)
    assert max(rise[-1], fall[-1]) < wave[-1, 0] - 2 * ring.lap_guess_ns * 1000
    # The counter agrees with the number of rising edges on ak
    count = sum(int(wave[-1, 3 + i] > half) << i for i in range(ring.counter_bits))
    assert count == len(rise) and 2 < count < 15
    low, _ = gaps(ring, wave)
    assert (low[1] > low[0]) == bool(winner)


def test_waves_change_nothing_else(monkeypatch, tmp_path):
    ring = Ring(coarse=1, laps=0.1, save=("bk",))
    monkeypatch.delenv("WAVES", raising=False)
    without = simulate(ring)
    monkeypatch.setenv("WAVES", "yes")
    monkeypatch.setattr("spice.ring.WAVES", tmp_path)
    assert np.array_equal(simulate(ring), without)
    text = (tmp_path / "coarse=1__laps=0.1.vcd").read_text()
    assert all(f" {n} $end" in text for n in ("ak", "bk", "winner", "q0"))
    assert text.count("\n#") == len(without)


def test_failed_simulation_is_an_error():
    with pytest.raises(RuntimeError):
        simulate(Ring(extra=["Xbad ak vdd no_such_cell"]))
