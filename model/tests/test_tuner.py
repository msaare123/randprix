# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""The tuner must follow "Deciding the next trim" in the architecture."""
import numpy as np
import pytest

from model.calibrate import calibrate
from model.mock_ring import Racer
from model.params import PARAMS
from model.stats import Result
from model.tuner import FAIL, MEASURE, PASS, Trim, Tuner

GOOD = Result(20_000, 300_000, 256, 0, 256)


def result(winner, total=200_000, tmo=0, races=256):
    """A rejected measurement that this edge has won."""
    return Result(0, total, (races - tmo) * (1 if winner else -1), tmo, races)


def started(trim=Trim(0, 0, 0x1234), **kw):
    tuner = Tuner(**kw)
    tuner.start(trim, full=False)
    return tuner


def test_starting_points():
    tuner = Tuner()
    tuner.start(Trim(3, -2, 0x1234), full=True)
    assert tuner.trim == (0, 0, 0xE270)
    tuner.start(Trim(3, -2, 0x1234), full=False)
    assert tuner.trim == (3, -2, 0x1234)


def test_full_search_never_starts_the_same():
    """Else a trim that is accepted, but fails the health tests, would come back every time."""
    tuner, starts = Tuner(), set()
    for _ in range(5):
        tuner.start(Trim(), full=True)
        starts.add(tuner.trim)
        assert tuner.decide(GOOD) == PASS
    assert len(starts) == 5


def test_accepted_keeps_the_trim():
    tuner = started(Trim(3, -2, 0x1234))
    assert tuner.decide(GOOD) == PASS
    assert tuner.trim == (3, -2, 0x1234)


@pytest.mark.parametrize("pol", [0, 1])
@pytest.mark.parametrize("winner", [0, 1])
def test_step_goes_against_the_winner(winner, pol):
    step = -1 if winner ^ pol else 1
    tuner = started(pol=pol)
    assert tuner.decide(result(winner)) == MEASURE
    assert tuner.trim == (0, step, 0x1234)
    assert tuner.decide(result(winner, total=31_743)) == MEASURE
    assert tuner.trim == (step, step, 0x1234)


def test_majority_of_finished_races_wins():
    # 124 of 247 finished races is a majority, 123 is not; timeouts do not count
    for wins, medium in ((124, -1), (123, 1)):
        tuner = started()
        tuner.decide(Result(0, 200_000, wins - (247 - wins), 9, 256))
        assert tuner.trim.medium == medium
    # An exact tie goes to 0
    tuner = started()
    tuner.decide(Result(0, 200_000, 0, 0, 256))
    assert tuner.trim.medium == 1


def test_coarse_only_below_124_laps():
    for total, trim in ((31_743, (1, 0)), (31_744, (0, 1))):
        tuner = started()
        tuner.decide(result(0, total))
        assert tuner.trim[:2] == trim


def test_nine_timeouts_mean_a_medium_step():
    for tmo, trim in ((8, (1, 0)), (9, (0, 1))):
        tuner = started()
        tuner.decide(result(0, 20_000, tmo, races=40))
        assert tuner.trim[:2] == trim


def test_coarse_at_its_end_becomes_medium():
    for winner, coarse, medium in ((0, 4, 1), (1, -4, -1)):
        tuner = started(Trim(coarse, 0, 0))
        tuner.decide(result(winner, 1000))
        assert tuner.trim[:2] == (coarse, medium)


def test_steps_reach_both_ends():
    for winner, sign in ((0, 1), (1, -1)):
        tuner = started()
        for _ in range(3):
            tuner.decide(result(winner))
        assert tuner.trim == (0, 3 * sign, 0x1234)
        for _ in range(4):
            tuner.decide(result(winner, 1000))
        assert tuner.trim == (4 * sign, 3 * sign, 0x1234)


def test_other_winner_takes_a_new_pattern():
    tuner = started(Trim(1, 1, 0x1234))
    tuner.decide(result(0))
    tuner.decide(result(1))
    assert tuner.trim[:2] == (1, 2) and tuner.trim.choice != 0x1234
    # The first measurement with the new pattern steps whatever the winner was
    new = tuner.trim.choice
    tuner.decide(result(1))
    assert tuner.trim == (1, 1, new)


def test_no_step_left_takes_a_new_pattern():
    for trim, winner in ((Trim(4, 3, 7), 0), (Trim(-4, -3, 7), 1)):
        tuner = started(trim)
        assert tuner.decide(result(winner, 1000)) == MEASURE
        assert tuner.trim[:2] == trim[:2] and tuner.trim.choice != 7


def test_gives_up_after_64_patterns():
    tuner = started(Trim(4, 3, 0))
    seen = {0}
    for _ in range(63):
        assert tuner.decide(result(0, 1000)) == MEASURE
        seen.add(tuner.trim.choice)
    assert len(seen) == 64
    assert tuner.decide(result(0, 1000)) == FAIL
    # The next search has all 64 again, and other patterns
    tuner.start(tuner.trim, full=False)
    assert tuner.decide(result(0, 1000)) == MEASURE
    assert tuner.trim.choice not in seen


def test_lfsr_visits_every_pattern():
    tuner = started(Trim(4, 3, 0))
    seen = set()
    for _ in range(65_535):
        tuner.patterns = 1
        tuner.decide(result(0, 1000))
        seen.add(tuner.trim.choice)
    assert len(seen) == 65_535 and 0 not in seen


@pytest.mark.parametrize("corner", PARAMS["ring"]["lap_ps"])
def test_failure_rate(corner):
    # "At most 0.8% at every corner"; larger studies give about 0.01%
    rng = np.random.default_rng(6)
    runs = [calibrate(Racer.sample(rng, corner), rng) for _ in range(3000)]
    assert sum(verdict == FAIL for verdict, _, _ in runs) <= 0.008 * len(runs)
    counts = [count for _, _, count in runs]
    if corner == "typical":     # "About 8 measurements on average, 99.9% need at most 53"
        assert np.mean(counts) == pytest.approx(8, abs=0.7)
        assert np.mean(np.array(counts) > 53) < 0.005


@pytest.mark.parametrize("level, noise", [(1, 0.32), (2, 0.21), (3, 0.17)])
def test_min_laps_keeps_the_thermal_spread(level, noise):
    """With less noise, a higher level still gives a thermal spread of 5 or more."""
    rng = np.random.default_rng(12)
    passed = 0
    for _ in range(300):
        racer = Racer.sample(rng, noise_ps=noise)
        verdict, trim, _ = calibrate(racer, rng, Tuner(min_laps=level))
        if verdict == PASS:
            passed += 1
            laps, sigma = racer.expected(racer.mismatch(*trim))
            assert laps > 0.97 * [960, 1300, 1700, 2000][level] and sigma > 5
    assert passed >= 0.95 * 300


def test_accepted_trim_is_well_matched():
    # "The trim must land between 0.8 and 1.8 ps", with some room for measuring noise
    rng = np.random.default_rng(7)
    for _ in range(300):
        racer = Racer.sample(rng)
        verdict, trim, _ = calibrate(racer, rng)
        assert verdict == PASS and 0.75 < abs(racer.mismatch(*trim)) < 1.9


def test_quick_search_after_a_small_drift():
    rng, counts = np.random.default_rng(8), []
    for _ in range(300):
        racer = Racer.sample(rng)
        _, trim, _ = calibrate(racer, rng)
        assert calibrate(racer, rng, trim=trim)[0] == PASS
        racer.offset_ps += rng.normal(0, 1.3)       # Typical for 27 to -20 C
        verdict, _, count = calibrate(racer, rng, trim=trim)
        assert verdict == PASS
        counts.append(count)
    assert np.mean(counts) < 8


def test_mismatch_beyond_the_trim_range_fails():
    rng = np.random.default_rng(9)
    racer = Racer.sample(rng)
    racer.offset_ps = 250.0
    verdict, _, count = calibrate(racer, rng)
    assert verdict == FAIL and 64 <= count <= 80
