# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""The racer in macro/racer must be the ring that SPICE simulates."""
import re

import pytest

from spice.racer_netlist import RTL, problems


def test_racer_is_the_simulated_ring():
    assert problems() == []


# One edit each: file, pattern, replacement. All must be noticed.
BROKEN = {
    "dummy flip-flop removed": ("racer.v", r"\(\* keep \*\)\s+sg13cmos5l_dfrbpq_1\s+dummy_bit_inst.*?\);", ""),
    "winner dummy removed": ("racer.v", r"\(\* keep \*\)\s+sg13cmos5l_inv_1\s+winner_dummy_inst.*?\);", ""),
    "dummy flip-flop on ak": ("racer.v", r"(dummy_bit_inst.*?\.CLK\s+\()bk", r"\1ak"),
    "select on pin A": ("racer_stage.v", r"\.A(\s+)\(in\),(\s+)\.B(\s+)\(sel_n\)",
                        r".A\1(sel_n),\2.B\3(in)"),
    "select inverted": ("racer_stage.v", r"\.B(\s+)\(sel_n\)", r".B\1(sel)"),
    "coarse cell too small": ("racer_stage.v", r"nand3_1(.*?),\s+\.C\s+\(sel\)", r"nand2_1\1"),
    "medium cell changed": ("racer_stage.v", "nand2_2", "nand2_1"),
    "kind of stage misspelled": ("racer_half.v", '"MEDIUM"', '"MEDUIM"'),
    "choice bits swapped with coarse": ("racer_half.v", r"\(sel\[g\]\)", "(sel[7 + g])"),
    "stage bypassed": ("racer_half.v", r"\.in(\s+)\(choice_0\)", r".in\1(medium_out)"),
    "halves share their trim": ("racer.v", r"sel\[29:15\]", "sel[14:0]"),
    "counter clocked by the wrong edge": ("racer.v", r"\{laps_n, ak\}", "{laps, ak}"),
}


@pytest.mark.parametrize("name", BROKEN)
def test_broken_racer_is_rejected(name, tmp_path):
    file, pattern, new = BROKEN[name]
    for path in RTL:
        text = path.read_text()
        if path.name == file:
            text, n = re.subn(pattern, new, text, count=1, flags=re.S)
            assert n == 1
        (tmp_path / path.name).write_text(text)
    found = problems(sorted(tmp_path.glob("*.v")))
    print(found)
    # Rejected for the change itself, not because the file could not be read
    assert re.search(r"simulated|expected 30 select", found[0])
