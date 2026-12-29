# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""The stats model must follow "Measuring the spread" in the architecture."""
import numpy as np
import pytest

from model.mock_ring import Racer, Races
from model.params import PARAMS
from model.stats import ACC_TOP, SUM_TOP, TMO_TOP, Result, Stats, measure, totals

T = (1234, 1, True)     # A timeout; its laps and winner must not count


def feed(races, **start):
    """Runs races through Stats. Returns the result and the number of races used."""
    s = Stats()
    s.start(**{"skip": 0, **start})
    for i, race in enumerate(races, 1):
        if (result := s.race(*race)) is not None:
            assert not s.busy
            return result, i
    return None, len(races)


def arrays(races):
    laps, winner, timeout = zip(*races)
    return Races(np.array(laps), np.array(winner), np.array(timeout))


def test_small_example_by_hand():
    # Differences 3, 4, then none around the timeout, then 10; the rest are equal
    races = [(100, 1, False), (103, 0, False), (99, 1, False), T,
             (500, 1, False), (510, 0, False)] + [(510, 0, False)] * 250
    result, used = feed(races)
    assert result == Result(acc=9 + 16 + 100, sum=302 + 500 + 251 * 510, lead=3 - 252, tmo=1, races=256)
    assert used == 256 and result.winner == 0


def test_difference_limit():
    for step, squared in ((254, 254 ** 2), (255, 255 ** 2), (256, 255 ** 2), (9000, 255 ** 2)):
        for a, b in ((0, step), (step, 0)):
            races = [(a, 0, False)] + [(b, 0, False)] * 255
            assert totals(arrays(races)).acc == squared
            assert feed(races)[0].acc == min(squared, ACC_TOP)


def test_sums_stop_at_their_top():
    alternating, _ = feed([(0 if i % 2 else 16383, 1, False) for i in range(256)])
    assert alternating == Result(ACC_TOP, SUM_TOP, 256, 0, 256)
    assert feed([(16383, 0, False)] * 256)[0] == Result(0, SUM_TOP, -256, 0, 256)
    assert feed([T] * 256)[0] == Result(0, 0, 0, TMO_TOP, 256)


def test_top_values_are_past_every_limit():
    """So a sum that has stopped gives the same verdict as the exact one."""
    limits, tuner = PARAMS["limits"].values(), PARAMS["tuner"]
    assert ACC_TOP >= max(x["acc_min"] for x in limits)
    assert SUM_TOP > max(PARAMS["limits"]["accept"]["sum_max"])
    assert SUM_TOP >= max(max(x["sum_min"]) for x in limits) and SUM_TOP >= tuner["coarse_below_sum"]
    assert TMO_TOP > max(x["tmo_max"] for x in limits) and TMO_TOP >= PARAMS["measure"]["stop_tmo"]
    # The registers may go past the top by one step, and must still hold it
    assert ACC_TOP - 1 + 2 * 255 - 1 < 1 << 15 and SUM_TOP - 1 + 16383 < 1 << 20


def test_early_stop_only_when_asked():
    races = [(700, 1, False), T] * 128
    result, used = feed(races, stop_early=True)
    assert used == 18 and result == Result(0, 9 * 700, 9, 9, 18)
    result, used = feed(races)
    assert used == 256 and result.tmo == TMO_TOP
    # Eight timeouts are not enough
    _, used = feed([T] * 8 + [(700, 1, False)] * 248, stop_early=True)
    assert used == 256


def test_skipped_races_leave_no_trace():
    races = [(50, 1, False), T, (9000, 1, False), (60, 1, False)] + [(700, 0, False)] * 256
    result, used = feed(races, skip=4)
    assert used == 260 and result == Result(0, 256 * 700, -256, 0, 256)


def test_restart_clears_partial_sums():
    s = Stats()
    assert s.race(700, 1, False) is None    # Idle: ignored
    s.start(skip=0)
    for race in [(1, 1, False), T, (9000, 1, False)]:
        s.race(*race)
    s.start(skip=0)
    results = [s.race(700, 0, False) for _ in range(256)]
    assert results[:-1] == [None] * 255
    assert results[-1] == Result(0, 256 * 700, -256, 0, 256)
    assert s.race(700, 0, False) is None    # Idle again


def test_arrays_give_the_same_result():
    rng = np.random.default_rng(2)
    for i in range(300):
        n = 256
        races = list(zip(rng.integers(0, 1 << rng.integers(1, 15), n).tolist(),
                         rng.integers(0, 2, n).tolist(),
                         (rng.random(n) < rng.choice([0, 0.02, 0.04, 0.5, 1])).tolist()))
        early = bool(i % 2)
        assert measure(arrays(races), early) == feed(races, stop_early=early)[0]
    with pytest.raises(ValueError):
        measure(arrays(races[:-1]))


@pytest.mark.parametrize("mismatch", [1.8, -2.3])
def test_acc_measures_the_spread(mismatch):
    # "Over 256 races the expected sum is 510 x sigma^2"
    rng, racer = np.random.default_rng(3), Racer()
    results = [totals(racer.race(mismatch, 256, rng)) for _ in range(2000)]
    laps, sigma = racer.expected(mismatch)
    assert np.mean([r.acc for r in results]) == pytest.approx(510 * sigma ** 2, rel=0.03)
    assert np.mean([r.sum for r in results]) == pytest.approx(256 * laps, rel=0.01)
    assert {r.lead for r in results} == {256 if mismatch > 0 else -256}
