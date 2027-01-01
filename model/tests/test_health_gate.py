# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""The gate must follow "Health tests and output" in the architecture."""
import math

import numpy as np
import pytest

from model.health_gate import CLOSED, HEALTH, OPEN, TESTING, HealthGate
from model.limits import LIMITS, accepted, past
from model.mock_ring import Racer
from model.stats import Result, measure

# Repeats, but is equal to the bit two before only half the time
CLEAN = [0, 0, 0, 1, 0, 1, 1, 1]
GOOD = Result(20_000, 300_000, 256, 0, 256)
WARN = Result(5_000, 300_000, 256, 0, 256)
FAIL = Result(4_000, 300_000, 256, 0, 256)


def opened():
    """A gate that has just opened, after 1024 clean bits."""
    gate = HealthGate()
    gate.passed()
    assert not any(gate.bit(CLEAN[i % 8]) for i in range(1024))
    assert gate.state == OPEN
    return gate


def test_closed_until_a_calibration_passes():
    gate = HealthGate()
    assert not any(gate.bit(CLEAN[i % 8]) for i in range(5000))
    assert gate.state == CLOSED and not gate.health_fail


def test_opens_after_1024_clean_bits():
    gate = HealthGate()
    gate.passed()
    for i in range(1023):
        assert not gate.bit(CLEAN[i % 8])
    assert gate.state == TESTING
    assert not gate.bit(1)
    assert gate.state == OPEN
    assert gate.bit(0)


@pytest.mark.parametrize("value", [0, 1])
def test_repetition_closes_at_61_not_60(value):
    gate = opened()
    gate.bit(1 - value)
    assert all(gate.bit(value) for _ in range(60))
    assert gate.bit(1 - value) and gate.state == OPEN
    assert all(gate.bit(value) for _ in range(60))
    assert not gate.bit(value)
    assert gate.state == CLOSED and gate.health_fail


def test_timeouts_repeat_the_last_bit():
    gate = opened()
    gate.bit(1 - gate.last)
    for _ in range(3):                  # A new bit ends the row, and the window does not see timeouts
        for _ in range(59):
            gate.timeout()
        position = gate.position
        assert gate.bit(1 - gate.last) and gate.position == position + 1
    for _ in range(30):
        gate.timeout()
    assert all(gate.bit(gate.last) for _ in range(29)) and gate.state == OPEN
    gate.timeout()
    assert gate.state == CLOSED and gate.health_fail and not gate.healthy


def test_only_timeouts_fail_while_testing_but_not_while_closed():
    gate = HealthGate()
    for _ in range(100):
        gate.timeout()
    assert not gate.health_fail
    gate.passed()
    for _ in range(60):
        gate.timeout()
    assert gate.state == TESTING
    gate.timeout()
    assert gate.state == CLOSED and gate.health_fail


def window(value, count):
    """1024 bits that start with value and hold it count times, with short runs."""
    others = set(np.linspace(1, 1022, 1024 - count).round().astype(int).tolist())
    assert len(others) == 1024 - count
    return [1 - value if i in others else value for i in range(1024)]


@pytest.mark.parametrize("value", [0, 1])
def test_proportion_closes_at_793_not_792(value):
    gate = opened()
    assert all(gate.bit(b) for b in window(value, 792))
    bits = window(value, 793)
    passed = [gate.bit(b) for b in bits]
    assert gate.state == CLOSED and gate.health_fail
    # Closes at the 793rd one, without waiting for the end of the window
    at = passed.index(False)
    assert bits[:at + 1].count(value) == 793 and not any(passed[at:])


def test_proportion_starts_again_with_each_window():
    gate = opened()
    # 792 at the end of one window and the start of the next do not add up
    for bits in (window(1, 792), window(0, 792), window(1, 792)):
        assert all(gate.bit(b) for b in bits)


def pattern(same):
    """1024 clean bits after an open gate, of which this many are equal to the one two before."""
    bits = [1, 1]
    differ = set(np.linspace(0, 1023, 1024 - same).round().astype(int).tolist())
    for i in range(1024):
        bits.append(bits[i] ^ (i in differ))
    return bits[2:]


@pytest.mark.parametrize("same, fails", [(792, 0), (793, 1), (232, 0), (231, 1), (512, 0), (0, 1)])
def test_pattern_limits(same, fails):
    gate = opened()
    passed = [gate.bit(b) for b in pattern(same)]
    assert passed == [True] * 1023 + [not fails]        # Only the end of the window decides
    assert gate.health_fail == fails and (gate.state == CLOSED) == fails


@pytest.mark.parametrize("bits", [[0, 1], [0, 0, 1, 1]])
def test_periodic_bits_never_open_the_gate(bits):
    gate = HealthGate()
    gate.passed()
    assert not any(gate.bit(bits[i % len(bits)]) for i in range(5000))
    assert gate.health_fail and not gate.healthy


def test_all_1024_equal_to_the_one_two_before():
    gate = opened()
    gate.bit(0), gate.bit(1)
    gate.calibrate()
    gate.passed()
    for i in range(1024):
        gate.bit(i & 1)
    assert gate.same == 1024 and gate.health_fail


def test_output_failure_reaches_open_gates_only():
    gate = HealthGate()
    gate.passed()
    gate.output_failed()
    assert gate.state == TESTING and not gate.health_fail
    gate = opened()
    gate.output_failed()
    assert gate.state == CLOSED and gate.health_fail and not gate.healthy


def test_failure_while_testing():
    gate = HealthGate()
    gate.passed()
    assert not any(gate.bit(1) for _ in range(61))
    assert gate.state == CLOSED and gate.health_fail


def test_only_a_pass_clears_a_failure():
    gate = opened()
    for _ in range(61):
        gate.bit(1)
    for i in range(3000):
        assert not gate.bit(CLEAN[i % 8])
    gate.calibrate()
    assert gate.health_fail
    gate.passed()
    assert not gate.health_fail and gate.state == TESTING


def test_search_does_not_trip_the_tests():
    gate = opened()
    gate.calibrate()
    assert not any(gate.bit(1) for _ in range(2000))
    assert not gate.health_fail
    # The repeats seen during the search do not count after the pass
    gate.passed()
    for i in range(1024):
        gate.bit(int(i < 60 or CLEAN[i % 8]))
    assert gate.state == OPEN


@pytest.mark.parametrize("results, warning, fail", [
    ([WARN], 0, 0),
    ([WARN, GOOD, WARN, GOOD, WARN], 0, 0),
    ([WARN, WARN], 1, 0),
    ([FAIL], 0, 0),
    ([FAIL, WARN], 1, 0),           # A result past fail is also past warning
    ([FAIL, WARN, FAIL], 1, 0),
    ([FAIL, GOOD, FAIL], 0, 0),
    ([FAIL, FAIL], 0, 1),           # No warning: the racer no longer streams
    ([WARN, FAIL, FAIL], 1, 1),
    ([WARN, WARN, GOOD, GOOD], 1, 0),   # A warning stays until a pass
])
def test_spread_needs_two_in_a_row(results, warning, fail):
    gate = opened()
    for result in results:
        gate.spread(result)
    assert (gate.spread_warning, gate.spread_fail) == (warning, fail)
    assert gate.state == (CLOSED if fail else OPEN)
    assert not gate.health_fail
    gate.passed()
    assert not gate.spread_warning and not gate.spread_fail


def test_spread_history_ends_with_a_calibration():
    gate = opened()
    gate.spread(FAIL)
    gate.calibrate()
    gate.spread(FAIL)       # Not open: ignored
    assert not gate.spread_fail
    gate.passed()
    for i in range(1024):
        gate.bit(CLEAN[i % 8])
    gate.spread(FAIL)
    assert gate.state == OPEN and not gate.spread_warning


def test_healthy_from_opening_to_failure():
    gate = HealthGate()
    assert not gate.healthy
    gate.passed()
    for i in range(1024):
        assert not gate.healthy             # Not at the pass, but when the gate opens
        gate.bit(CLEAN[i % 8])
    assert gate.healthy
    # A calibration of a healthy racer changes nothing until it fails
    gate.calibrate()
    assert gate.healthy
    gate.passed()
    assert gate.healthy
    gate.calibrate()
    gate.rejected()
    assert not gate.healthy and not gate.health_fail
    for fail in (lambda g: [g.bit(1) for _ in range(61)], lambda g: [g.spread(FAIL) for _ in range(2)]):
        gate = opened()
        fail(gate)
        assert not gate.healthy
        gate.passed()
        assert not gate.healthy


def test_limits_are_exact():
    def result(acc=20_000, total=300_000, tmo=0):
        return Result(acc, total, 0, tmo, 256)
    for name, acc, total, tmo in (("warning", 6272, 193_000, 8), ("fail", 4608, 174_300, 16)):
        assert not past(result(acc, total, tmo), name)
        assert past(result(acc=acc - 1), name)
        assert past(result(total=total - 1), name)
        assert past(result(tmo=tmo + 1), name)
    assert accepted(result(12_750, 245_800, 8)) and accepted(result(total=563_200))
    for bad in (result(acc=12_749), result(total=245_799), result(total=563_201), result(tmo=9)):
        assert not accepted(bad)


@pytest.mark.parametrize("level, accept, most, warning, fail", [
    (0, 245_800, 563_200, 193_000, 174_300), (1, 332_800, 768_000, 261_376, 236_032),
    (2, 435_200, 768_000, 341_760, 308_480), (3, 512_000, 768_000, 401_920, 363_008)])
def test_min_laps_moves_all_limits(level, accept, most, warning, fail):
    def result(total):
        return Result(20_000, total, 0, 0, 256)
    assert accepted(result(accept), level) and accepted(result(most), level)
    assert not accepted(result(accept - 1), level) and not accepted(result(most + 1), level)
    for name, low in (("warning", warning), ("fail", fail)):
        assert not past(result(low), name, level) and past(result(low - 1), name, level)


def test_no_min_laps_level_is_weaker():
    for name in ("accept", "warning", "fail"):
        lows = LIMITS[name]["sum_min"]
        assert len(lows) == 4 and lows == sorted(set(lows))


def test_gate_uses_min_laps():
    for level, closed in ((0, False), (3, True)):
        gate = opened()
        gate.min_laps = level       # Also while running, from the next result
        for _ in range(2):
            gate.spread(GOOD)
        assert (gate.state == CLOSED) == closed
    # 330,000 is fine at level 0, but past the warning limit at level 2
    for level, warning in ((0, False), (2, True)):
        gate = opened()
        gate.min_laps = level
        for _ in range(2):
            gate.spread(Result(20_000, 330_000, 256, 0, 256))
        assert gate.state == OPEN and gate.spread_warning == warning


def test_cutoffs_follow_sp800_90b():
    # Half a bit of entropy: the likelier value has probability 2^-0.5
    p, n = 2 ** -0.5, HEALTH["window"]
    assert HEALTH["repeat_max"] == 1 + math.ceil(30 / 0.5)
    def tail(k):
        return math.fsum(math.exp(math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1)
                                  + i * math.log(p) + (n - i) * math.log(1 - p)) for i in range(k, n + 1))
    # 1 + CRITBINOM: the smallest cutoff with a false alarm rate of at most 2^-20
    cutoff = HEALTH["proportion_max"]
    assert tail(cutoff) <= 2 ** -20 < tail(cutoff - 1)


def test_healthy_racer_streams():
    rng, racer, gate = np.random.default_rng(4), Racer(), HealthGate()
    gate.passed()
    passed = sum(gate.bit(int(b)) for b in racer.race(1.8, 50_000, rng).bit)
    assert gate.state == OPEN and passed == 50_000 - 1024
    for _ in range(200):
        gate.spread(measure(racer.race(1.8, 256, rng)))
    assert not gate.spread_warning


def test_badly_matched_racer_is_stopped():
    rng, racer, gate = np.random.default_rng(5), Racer(), opened()
    for _ in range(2):
        gate.spread(measure(racer.race(5.0, 256, rng)))
    assert gate.spread_fail and gate.state == CLOSED
