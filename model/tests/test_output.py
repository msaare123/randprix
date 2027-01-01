# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Combiner and shift register, alone and as a chain from mock ring to bytes."""
from itertools import product

import numpy as np
import pytest

from model.combiner import alarm, combiner
from model.health_gate import HealthGate
from model.mock_ring import Racer
from model.shift_reg import ShiftReg


def test_combiner_one_racer():
    assert combiner([1], [1], [1]) == ([True], True, 1)
    assert combiner([1], [0], [1]) == ([False], False, 0)
    assert combiner([0], [1], [1]) == ([True], False, 0)


def test_combiner_two_racers():
    for v0, v1, d0, d1 in product((0, 1), repeat=4):
        both = bool(v0 and v1)
        assert combiner([1, 1], [v0, v1], [d0, d1]) == ([both] * 2, both, (d0 ^ d1) if both else 0)
        # A closed channel is emptied, and neither delays nor changes the output
        assert combiner([1, 0], [v0, v1], [d0, d1]) == ([bool(v0), True], bool(v0), d0 if v0 else 0)
        assert combiner([0, 0], [v0, v1], [d0, d1]) == ([True, True], False, 0)


def test_combiner_min_usable():
    # Too few open: no output, but the racers are emptied and keep running
    assert combiner([1, 0], [1, 1], [1, 1], min_usable=2) == ([True, True], False, 0)
    assert combiner([1, 1], [1, 1], [1, 0], min_usable=2) == ([True, True], True, 1)


def test_alarm():
    assert alarm([0, 0], [1, 1]) and not alarm([1, 0], [1, 1]) and not alarm([1, 1], [1, 1])
    assert alarm([1, 0], [0, 1])            # Healthy, but switched off
    assert alarm([1, 0], [1, 1], min_usable=2) and not alarm([1, 1], [1, 1], min_usable=2)


def push(reg, bits):
    for b in bits:
        reg.push(b)


def test_valid_needs_8_new_bits():
    reg = ShiftReg()
    push(reg, range(7))
    assert not reg.valid and reg.read() is None
    push(reg, [7])
    assert reg.valid and reg.read() == list(range(8))
    assert not reg.valid and reg.read() is None
    # Seven new bits and one old one are not enough
    push(reg, range(10, 17))
    assert not reg.valid and reg.read() is None
    push(reg, [17])
    assert reg.read() == list(range(10, 18))


def test_unread_bits_flow_through():
    reg = ShiftReg()
    push(reg, range(20))
    assert reg.valid and reg.read() == list(range(12, 20))


def test_clear_starts_the_count_again():
    reg = ShiftReg()
    push(reg, range(8))
    reg.clear()
    assert not reg.valid and reg.read() is None
    push(reg, range(10, 17))
    assert not reg.valid
    push(reg, [17])
    assert reg.read() == list(range(10, 18))


def test_no_gaps_if_the_source_waits_for_the_read():
    """RAW and LAP modes: the source sends only while no byte is valid."""
    rng, reg = np.random.default_rng(10), ShiftReg()
    got, sent = [], 0
    while sent < 4000:
        if rng.random() < 0.05 and reg.valid:
            got += reg.read()
        if rng.random() < 0.5 and not reg.valid:
            reg.push(sent)
            sent += 1
    assert got == list(range(len(got))) and len(got) > 3900


@pytest.mark.parametrize("n_racers", [1, 2, 3, 4])
def test_chain_from_ring_to_bytes(n_racers):
    """Random timing, and racer 0 fails half way. Every bit sent is a new one
    that all gates open at that moment have passed."""
    rng = np.random.default_rng(11)
    n = 12_000
    raw = [Racer().race(1.8, n, rng).bit.tolist() for _ in range(n_racers)]
    raw[0][n // 2:] = [1] * (n - n // 2)
    gates, reg = [HealthGate() for _ in raw], ShiftReg()
    for gate in gates:
        gate.passed()
    waiting = [None] * n_racers             # Bit each channel offers
    made, sent = [], []
    next_race, failed_at = [0] * n_racers, None
    while all(i < n for i in next_race):
        for r, gate in enumerate(gates):
            if waiting[r] is None and rng.random() < 0.3:
                bit = raw[r][next_race[r]]
                next_race[r] += 1
                if gate.bit(bit):
                    waiting[r] = bit
        is_open = [g.state == "OPEN" for g in gates]
        offered = list(waiting)
        tready, valid, data = combiner(is_open, [w is not None for w in waiting],
                                       [w or 0 for w in waiting])
        waiting = [None if t else w for t, w in zip(tready, waiting)]
        if valid:
            assert data == sum(o for o, g in zip(offered, is_open) if g) % 2
            made.append(data)
            reg.push((len(made) - 1, data))
        if gates[0].health_fail and failed_at is None:
            failed_at = len(made)
        if rng.random() < 0.05:
            sent += reg.read() or []
    assert failed_at is not None and gates[0].state == "CLOSED"
    if n_racers == 1:
        assert len(made) == failed_at       # Output stops
    else:
        assert len(made) > failed_at + 1000 and gates[1].state == "OPEN"
    order = [i for i, _ in sent]
    assert len(sent) > 1000 and order == sorted(set(order))
    assert all(made[i] == bit for i, bit in sent)
    assert np.mean(made[:failed_at]) == pytest.approx(0.5, abs=0.04)
