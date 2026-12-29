# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0

from itertools import product

from model.trim_dec import trim_dec


def fields(sel):
    """(coarse, medium, choice) bits of half A, then of half B."""
    assert 0 <= sel < 1 << 30
    return [(h & 0xF, h >> 4 & 7, h >> 7) for h in (sel & 0x7FFF, sel >> 15)]


def test_examples_by_hand():
    assert trim_dec(0, 0, 0) == 0
    assert fields(trim_dec(2, -3, 0xA15C)) == [(0b0011, 0b111, 0x5C), (0, 0, 0xA1)]
    assert fields(trim_dec(-4, 1, 0x00FF)) == [(0, 0, 0xFF), (0b1111, 0b001, 0)]


def test_every_code():
    for coarse, medium, choice in product(range(-8, 8), range(-8, 8), (0, 0x5555, 0x8001, 0xFFFF)):
        c, m = min(max(coarse, -4), 4), min(max(medium, -3), 3)
        a, b = fields(trim_dec(coarse, medium, choice))
        # Coarse is the number of stages selected in A minus those in B, medium the reverse
        assert a[0].bit_count() - b[0].bit_count() == c and (a[0] == 0 or b[0] == 0)
        assert b[1].bit_count() - a[1].bit_count() == m and (a[1] == 0 or b[1] == 0)
        assert a[2] | b[2] << 8 == choice


def test_each_choice_bit_has_its_own_select():
    assert len({trim_dec(0, 0, 1 << i) for i in range(16)}) == 16
