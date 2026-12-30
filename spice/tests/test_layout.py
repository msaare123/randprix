# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""The finished layout in macro/racer/layout, without ngspice."""
import re
import subprocess

import pytest

from spice.ring import Ring, ring_cells
from spice.wires import LAYOUT, connect, read_spef


def wires(path=LAYOUT):
    lines, nodes, _ = ring_cells(Ring(counter_bits=14))
    return nodes, *connect(lines, path)


def test_layout_was_built_from_these_sources():
    folder = LAYOUT.parent
    r = subprocess.run(["shasum", "-a", "256", "-c", folder / "sources.sha256"],
                       cwd=folder.parents[2], capture_output=True, text=True)
    assert r.returncode == 0, f"run make racer-gds, then the SPICE checks:\n{r.stdout}{r.stderr}"


def test_both_halves_have_the_same_wires():
    nodes, _, _, caps = wires()
    other = {n: "b" + n[1:] for n in nodes if n[0] == "a"}
    assert len(other) == len(nodes) / 2
    # The counter runs past half A only, which leaves a small difference. The load
    # of winner depends on the chip, so spice/full.py assumes the worst
    assert max(abs(caps[a] - caps[b]) for a, b in other.items()) < 0.6


def test_half_b_has_the_resistances_of_half_a():
    def resistances(half):
        return {name.replace("half_b", "half_a"): sorted(round(r[2], 1) for r in res)
                for name, _, _, _, res in read_spef(LAYOUT)
                if name.startswith(half) and not name.endswith("sel_n")}
    a, b = resistances("half_a"), resistances("half_b")
    assert len(a) > 50 and a.keys() == b.keys()
    assert sum(a[n] != b[n] for n in a) == 0


def test_every_pin_of_the_ring_reaches_its_net():
    # Follow the resistors from every input pin to the driver of its net
    before = ring_cells(Ring(counter_bits=14))[0]
    _, lines, parts, _ = wires()
    joined = {}
    for part in parts:
        if part.startswith("R"):
            _, a, b, _ = part.split()
            joined.setdefault(a, set()).add(b)
            joined.setdefault(b, set()).add(a)
    for old, new in zip(before, lines):
        for net, node in zip(old.split()[1:-3], new.split()[1:-3]):
            reached, todo = set(), [node]
            while todo:
                n = todo.pop()
                if n not in reached:
                    reached.add(n)
                    todo += joined.get(n, ())
            assert net in reached


@pytest.mark.parametrize("pattern, new, message", [
    (r"^(\*\d+) ak$", r"\1 other\n\1x ak", None),                       # A net name alone does not matter
    (r"^\*I \S+:CLK I \*D sg13cmos5l_dfrbpq_1\n", "", "pins without a wire"),
    (r"^(\*\d+) half_a_inst\S+inv_0_inst$", r"\1 half_a_inst.start_inst", "."),
])
def test_broken_layout_is_rejected(tmp_path, pattern, new, message):
    text, n = re.subn(pattern, new, LAYOUT.read_text(), count=1, flags=re.M)
    assert n == 1
    path = tmp_path / "racer.spef"
    path.write_text(text)
    if message:
        with pytest.raises((ValueError, KeyError), match=message):
            wires(path)
    else:
        wires(path)
