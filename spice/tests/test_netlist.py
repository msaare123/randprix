# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Rules for the ring cells in the architecture, checked without a simulation."""
import re

import pytest

from spice.ring import ORDER, Ring, netlist, ring_cells

TRIMS = [Ring(), Ring(coarse=4, medium=-3, choice=0xA15C), Ring(coarse=-2, medium=3, choice=0xFFFF)]


def parsed(ring):
    """{instance: (cell, nodes)}"""
    out = {}
    for line in ring_cells(ring)[0]:
        name, *nodes, cell = line.split()
        out[name] = (cell.removeprefix("sg13cmos5l_"), nodes)
    return out


def test_order_of_stages():
    assert [ORDER.count(k) for k in "CMni"] == [4, 3, 8, 8]
    # Every trim stage has an even number of inverters before it
    assert all(ORDER[:i].count("i") % 2 == 0 for i, k in enumerate(ORDER) if k != "i")


@pytest.mark.parametrize("ring", TRIMS)
def test_cells(ring):
    cells = [cell for cell, _ in parsed(ring).values()]
    count = {c: cells.count(c) for c in set(cells)}
    # Per half: the start NAND, 15 trim stages of three NANDs and 8 inverters.
    # Then two flip-flops with their inverters, and the winner pair.
    assert count == {"nand2_1": 2 * (1 + 15 + 15 + 8), "nand3_1": 8, "nand2_2": 6,
                     "inv_1": 16 + 4, "dfrbpq_1": 2}


@pytest.mark.parametrize("ring", TRIMS)
def test_select_is_never_on_the_upper_transistor(ring):
    for name, (cell, nodes) in parsed(ring).items():
        if re.fullmatch(r"X[ab]s\d+[ab]", name):
            _, upper, *select = nodes[:-2]
            assert upper not in ("vdd", "vss") and set(select) <= {"vdd", "vss"}


@pytest.mark.parametrize("ring", TRIMS)
def test_one_path_of_each_stage_is_on(ring):
    cells = parsed(ring)
    stages = [n[:-1] for n in cells if re.fullmatch(r"X[ab]s\d+a", n)]
    assert len(stages) == 30
    for s in stages:
        assert {cells[s + "a"][1][2], cells[s + "b"][1][2]} == {"vdd", "vss"}


def test_ak_and_bk_have_equal_loads():
    def loads(node, ring):
        return sorted((cell, nodes.index(node)) for cell, nodes in parsed(ring).values()
                      if node in nodes[1:])
    assert loads("ak", Ring()) == loads("bk", Ring())
    broken = Ring(dummies=False)
    assert loads("ak", broken) != loads("bk", broken)


def test_unknown_node_is_an_error():
    with pytest.raises(ValueError):
        netlist(Ring(extra_ff={"nonsense": 5}))
