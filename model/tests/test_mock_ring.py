# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""The mock ring must give the numbers in the architecture."""
import numpy as np
import pytest

from model.params import PARAMS
from model.mock_ring import Racer, bit_bias

LAP = PARAMS["ring"]["lap_ps"]
RACES = PARAMS["measure"]["races"]


@pytest.fixture
def rng():
    return np.random.default_rng(1)


# "How well it must match": mismatch, average laps, race time in us, spread.
# The architecture rounds the fail limit to 2.5 ps; 681 laps is 2.54 ps.
TABLE = [(5.0, 350, 1.4, 1.9), (2.54, 681, 2.8, 5.1), (2.3, 754, 3.1, 6.0),
         (1.8, 960, 3.9, 8.6), (1.5, 1150, 4.7, 11), (0.8, 2200, 8.9, 29)]


@pytest.mark.parametrize("mismatch, laps, time_us, sigma", TABLE)
@pytest.mark.parametrize("sign", [1, -1])
def test_spread_table(rng, mismatch, laps, time_us, sigma, sign):
    r = Racer().race(sign * mismatch, 40_000, rng)
    assert not r.timeout.any()
    assert r.laps.mean() == pytest.approx(laps, rel=0.025)
    assert r.laps.mean() * LAP["typical"] / 1e6 == pytest.approx(time_us, rel=0.025)
    assert r.laps.std() == pytest.approx(sigma, rel=0.04)


def test_well_matched_ring_times_out(rng):
    for mismatch in (0.4, -0.4, 0.0):
        assert Racer().race(mismatch, 1000, rng).timeout.all()


@pytest.mark.parametrize("corner", LAP)
@pytest.mark.parametrize("mismatch", [5.0, -2.5, 1.5])
def test_fast_model_matches_walk(rng, corner, mismatch):
    n, racer = 20_000, Racer(lap_ps=LAP[corner])
    walk, fast = racer.walk(mismatch, n, rng), racer.race(mismatch, n, rng)
    sigma = walk.laps.std()
    # Four standard errors, and half a lap for the simplified last step
    assert abs(walk.laps.mean() - fast.laps.mean()) < 0.5 + 4 * sigma * (2 / n) ** 0.5
    assert fast.laps.std() == pytest.approx(sigma, rel=0.03, abs=0.05)
    assert (walk.winner == fast.winner).all()
    assert (walk.timeout == fast.timeout).all()


def test_fast_model_matches_walk_near_timeout(rng):
    # The average race ends right at the timeout, so about half of them make it
    racer = Racer()
    m = racer.distance_ps / racer.max_laps
    walk, fast = racer.walk(m, 4000, rng), racer.race(m, 4000, rng)
    assert 0.4 < walk.timeout.mean() < 0.6
    assert walk.timeout.mean() == pytest.approx(fast.timeout.mean(), abs=0.05)


def test_flicker_changes_the_mismatch_between_races(rng):
    racer, n = Racer(flicker_ps=0.1), 20_000
    walk, fast = racer.walk(2.0, n, rng), racer.race(2.0, n, rng)
    laps, thermal = racer.expected(2.0)
    # A change of 0.1 ps in 2 ps moves the finish by 5%, on top of the thermal spread
    sigma = (thermal ** 2 + (laps * 0.05) ** 2) ** 0.5
    for races in (walk, fast):
        assert races.laps.std() == pytest.approx(sigma, rel=0.05)


def test_mismatch_sets_the_winner(rng):
    assert Racer().walk(3.0, 200, rng).winner.all()
    assert not Racer().walk(-3.0, 200, rng).winner.any()


# "On the slowest chips ... 5, 3.5 and 3 at 960, 754 and 681 laps"
@pytest.mark.parametrize("laps, sigma", [(960, 5.0), (754, 3.5), (681, 3.0)])
def test_lap_limits_fit_the_slowest_chip(rng, laps, sigma):
    racer = Racer(lap_ps=LAP["slow"])
    r = racer.race(racer.distance_ps / laps, 40_000, rng)
    assert r.laps.mean() == pytest.approx(laps, rel=0.01)
    assert r.laps.std() == pytest.approx(sigma, rel=0.03)


def test_limits_agree_with_sigma_and_laps():
    # Expected acc is 510 sigma^2, and sum is 256 times the average
    for name, sigma, laps in (("accept", 5, 960), ("warning", 3.5, 754), ("fail", 3, 681)):
        limit = PARAMS["limits"][name]
        assert limit["acc_min"] == pytest.approx(510 * sigma ** 2, rel=0.01)
        assert limit["sum_min"][0] == pytest.approx(RACES * laps, rel=0.001)
    assert PARAMS["limits"]["accept"]["sum_max"] == [RACES * n for n in (2200, 3000, 3000, 3000)]


# Noise per lap that each MINLAPS level is made for
@pytest.mark.parametrize("level, noise", enumerate([0.5, 0.32, 0.21, 0.17]))
def test_min_laps_levels_fit_the_slowest_chip(level, noise):
    racer = Racer(lap_ps=LAP["slow"], noise_ps=noise)
    for name, sigma in (("accept", 5), ("warning", 3.5), ("fail", 3)):
        laps = PARAMS["limits"][name]["sum_min"][level] / RACES
        assert racer.expected(racer.distance_ps / laps)[1] == pytest.approx(sigma, rel=0.05)


# "Requirements": bias of laps[1]
@pytest.mark.parametrize("sigma, bias", [(2, 5e-3), (3, 1e-5), (5, 3e-14)])
def test_bias_of_the_random_bit(sigma, bias):
    assert bit_bias(sigma) == pytest.approx(bias, rel=0.25)


def test_lowest_bit_is_biased_at_any_spread():
    for sigma in (3, 5, 10):
        for miss_bit in (0, 1):
            assert bit_bias(sigma, bit=0, miss_bit=miss_bit) == pytest.approx(0.015, rel=0.01)


@pytest.mark.parametrize("miss_bit, sign", [(0, -1), (1, 1)])
def test_simulated_bias(rng, miss_bit, sign):
    n = 2_000_000
    r = Racer(miss_bit=miss_bit).race(1.8, n, rng)
    error = 0.5 / n ** 0.5
    assert abs(r.bit.mean() - 0.5) < 4 * error
    assert (r.laps & 1).mean() - 0.5 == pytest.approx(sign * 0.015, abs=4 * error)


def test_trim_adds_up():
    choice = np.zeros(16)
    choice[3], choice[15] = 2.0, -7.0
    racer = Racer(offset_ps=10.0, choice_ps=choice)
    assert racer.mismatch() == 10.0
    assert racer.mismatch(coarse=-1, medium=2, choice=0x8008) == 10 - 28 + 10 + 2 - 7
    for bad in ({"coarse": 5}, {"coarse": -5}, {"medium": 4}, {"medium": -4}):
        with pytest.raises(ValueError):
            racer.mismatch(**bad)


def test_population(rng):
    racers = [Racer.sample(rng) for _ in range(4000)]
    assert np.std([r.offset_ps for r in racers]) == pytest.approx(20, rel=0.05)
    # "A new 16-bit pattern moves the offset by about 8 ps (1 sigma)"
    moves = [r.mismatch(choice=int(rng.integers(1 << 16))) - r.mismatch(choice=int(rng.integers(1 << 16)))
             for r in racers]
    assert np.std(moves) == pytest.approx(8, rel=0.1)
