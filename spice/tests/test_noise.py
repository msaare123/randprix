# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Checks the noise injection against a circuit with a known answer."""
import subprocess

import numpy as np
import pytest

from spice.noise import DT_PS, current_sources, ring_transistors, thermal_currents
from spice.ring import Ring

BOLTZMANN = 1.380649e-23


def test_resistor_and_capacitor_give_kt_over_c(tmp_path):
    # 5 kohm and 10 fF: about the speed and size of a ring node
    r, c, temp, circuits = 5e3, 10e-15, 300.15, 40
    times = np.arange(0, 40_000, DT_PS)
    parts = [("", f"n{i}", "vss") for i in range(circuits)]
    density = np.full((len(times), circuits), 4 * BOLTZMANN * temp / r)
    current = thermal_currents(times, density, np.random.default_rng(1))
    lines, files = current_sources(parts, times, current)
    for name, content in files.items():
        (tmp_path / name).write_text(content)
    names = " ".join(f"v(n{i})" for i in range(circuits))
    (tmp_path / "rc.sp").write_text("\n".join([
        "* RC noise", *(f"R{i} n{i} 0 {r}\nC{i} n{i} 0 {c}" for i in range(circuits)), *lines,
        ".options method=trap", ".tran 2.5p 40n 0 2.5p", ".control", "set wr_singlescale", "run",
        f"wrdata out.dat {names}", "quit", ".endc", ".end"]) + "\n")
    subprocess.run(["ngspice", "-b", "rc.sp"], cwd=tmp_path, capture_output=True, timeout=100, check=True)
    volts = np.loadtxt(tmp_path / "out.dat")[200:, 1:]
    assert volts.std() == pytest.approx((BOLTZMANN * temp / c) ** 0.5, rel=0.05)


def test_every_ring_transistor_has_noise():
    parts = ring_transistors(Ring())
    # Per half: 42 NANDs with 4 transistors, 4 with 6, and 8 inverters with 2
    assert len(parts) == 2 * (4 * (1 + 15 + 15 + 8 + 3) + 6 * 4 + 2 * 8) == len({p[0] for p in parts})
