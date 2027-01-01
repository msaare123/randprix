# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Builds the racer ring from library cells and simulates it in ngspice.

  Ring       everything that describes one simulation
  netlist    the circuit, cell by cell
  simulate   runs ngspice and returns the waveforms
  drift      how the gap between the edges changes per lap

The gap is the time `ak` stays low in each lap. A positive drift widens it, the
same sign as in model/mock_ring.py. Run spice/setup.sh once before use.

With WAVES=yes, every simulation also leaves its waves in spice/.out/waves, in a
file named after the settings of the ring. Open it with surfer or gtkwave.
"""
import os
import random
import re
import shutil
import subprocess
import tempfile
import zlib
from dataclasses import dataclass, field, fields, replace
from pathlib import Path

import numpy as np

from model.trim_dec import trim_dec
from spice.wires import connect

TOOLS = Path(os.environ.get("SPICE_TOOLS", Path(__file__).parent / ".tools"))
PDK = TOOLS / "pdk/ihp-sg13cmos5l"
CELLS = PDK / "libs.ref/sg13cmos5l_stdcell/spice/sg13cmos5l_stdcell.spice"
MODELS = PDK / "libs.tech/ngspice/models"
CELL = "sg13cmos5l_"
WAVES = Path(__file__).parent / ".out/waves"

# One half of the ring after its NAND: 4 coarse (C), 3 medium (M) and 8 choice (n)
# stages between 8 inverters (i). Every trim stage follows an even number of them.
ORDER = "CMnnii CMnnii CMnnii Cnnii".replace(" ", "")
# Position of each kind in the 15 select bits of one half, as in trim_dec
FIRST_BIT = {"C": 0, "M": 4, "n": 7}


@dataclass
class Ring:
    coarse: int = 0
    medium: int = 0
    choice: int = 0
    corner: str = "tt"          # tt, ss, ff, sf or fs
    temp: float = 27.0
    vdd: float = 1.2
    seed: int = 0               # Not 0: random transistor mismatch from this seed
    laps: float = 2.3           # Length of the simulation, in typical laps
    wire_ff: float = 1.5        # Guessed wiring on every ring node
    layout: Path | None = None  # SPEF file whose wires replace wire_ff
    counter_bits: int = 1       # Ripple counter flip-flops on ak
    dummies: bool = True        # Dummy flip-flop and inverter on bk
    winner_ff: float = 10.0     # Wiring on the output of the winner inverter
    dummy_ff: float = 10.0      # The same on its dummy; must be equal
    skew_ps: float = 0.0        # Head start for a shorter race; positive widens the gap
    step_ps: float = 5.0
    extra: list = field(default_factory=list)       # More netlist lines
    extra_ff: dict = field(default_factory=dict)    # More wiring, by node name
    files: dict = field(default_factory=dict)       # Files that extra reads, by name
    save: tuple = ()

    @property
    def lap_guess_ns(self):
        """Rough lap time, only to choose the simulated time."""
        slow = {"ss": 1.25, "ff": 0.85}.get(self.corner, 1.0)
        return 4.1 * slow * (1.2 / self.vdd) ** 1.6 * (1 + 0.0012 * (self.temp - 27))


def half_cells(name, sel, start, inp, out):
    """Cell lines of one half, and the names of its nodes."""
    lines = [f"Xn{name} {name}0 {inp} {start} vdd vss {CELL}nand2_1"]
    nodes, prev, count = [f"{name}0"], f"{name}0", {"C": 0, "M": 0, "n": 0}
    for i, kind in enumerate(ORDER):
        node = out if i == len(ORDER) - 1 else f"{name}{i + 1}"
        cell = f"{name}s{i}"
        if kind == "i":
            lines.append(f"X{cell} {node} {prev} vdd vss {CELL}inv_1")
        else:
            on = sel >> (FIRST_BIT[kind] + count[kind]) & 1
            count[kind] += 1
            # The select signals are on pin B, the lower transistor
            first, second = ("vss", "vdd") if on else ("vdd", "vss")
            other = {"C": f"{second} {second} vdd vss {CELL}nand3_1",
                     "M": f"{second} vdd vss {CELL}nand2_2",
                     "n": f"{second} vdd vss {CELL}nand2_1"}[kind]
            lines += [f"X{cell}a {cell}p {prev} {first} vdd vss {CELL}nand2_1",
                      f"X{cell}b {cell}q {prev} {other}",
                      f"X{cell}c {node} {cell}p {cell}q vdd vss {CELL}nand2_1"]
            nodes += [f"{cell}p", f"{cell}q"]
        nodes.append(node)
        prev = node
    return lines, nodes


def ring_cells(ring):
    """(cell lines, ring nodes, wire lines) of the racer.

    The cells are both halves, counter, winner inverter and dummies.
    """
    sel = trim_dec(ring.coarse, ring.medium, ring.choice)
    a, nodes_a = half_cells("a", sel & 0x7FFF, "start_a", "bk", "ak")
    b, nodes_b = half_cells("b", sel >> 15, "start_b", "ak", "bk")
    lines, clock = a + b, "ak"
    for i in range(ring.counter_bits):
        lines += [f"Xff{i} q{i} {clock} qn{i} rstb vdd vss {CELL}dfrbpq_1",
                  f"Xfi{i} qn{i} q{i} vdd vss {CELL}inv_1"]
        clock = f"qn{i}"
    lines += [f"Xwa winner ak vdd vss {CELL}inv_1"]
    if ring.dummies:
        lines += [f"Xfd qd bk qnd rstb vdd vss {CELL}dfrbpq_1",
                  f"Xfe qnd qd vdd vss {CELL}inv_1",
                  f"Xwb wnb bk vdd vss {CELL}inv_1"]
    wires = []
    if ring.layout:
        lines, wires, _ = connect(lines, ring.layout)
    return lines, list(dict.fromkeys(nodes_a + nodes_b)), wires


def vector(name):
    """ngspice name of a saved node voltage, or of a device value such as @n.x[sid]."""
    return name if name.startswith("@") else f"v({name})"


def netlist(ring, cells_file=CELLS):
    lines, nodes, wires = ring_cells(ring)
    wire_ff = 0 if ring.layout else ring.wire_ff
    corner = f"mos_{ring.corner}" + ("_mismatch" if ring.seed else "")
    stop = 1.0 + ring.laps * ring.lap_guess_ns
    out = ["* Edge-racing ring", f".lib {MODELS}/cornerMOSlv.lib {corner}",
           f".include {cells_file}", f".temp {ring.temp}",
           ".options reltol=1e-4 abstol=1e-12 vntol=1e-6 method=trap klu",
           "Vss vss 0 0", f"Vdd vdd 0 {ring.vdd}",
           *(f"Vstart_{h} start_{h} 0 pwl(0 0 {t}n 0 {t + 0.05}n {ring.vdd})"
             for h, t in (("a", 1 + max(-ring.skew_ps, 0) / 1000),
                          ("b", 1 + max(ring.skew_ps, 0) / 1000))),
           f"Vrst rstb 0 pwl(0 0 .5n 0 .55n {ring.vdd})", *lines, f"Cwin winner 0 {ring.winner_ff}f"]
    if ring.dummies:
        out.append(f"Cwnb wnb 0 {ring.dummy_ff}f")
    unknown = set(ring.extra_ff) - set(nodes)
    if unknown:
        raise ValueError(f"no such ring node: {unknown}")
    out += [f"Cw{i} {n} 0 {wire_ff + ring.extra_ff.get(n, 0):.4f}f"
            for i, n in enumerate(nodes)]
    out += [*wires, *ring.extra, ".save " + " ".join(vector(n) for n in ("ak", *ring.save)),
            f".tran {ring.step_ps}p {stop:.3f}n 0 {ring.step_ps}p"]
    return out


def mismatch_cells(folder):
    """The cell library with random mismatch switched on in every transistor."""
    path = Path(folder) / "cells_mm.spice"
    out = []
    for line in CELLS.read_text().split("\n"):
        out.append(line + " mm_ok=1" if line.startswith("X") else line)
    path.write_text("\n".join(out))
    return path


def wave_name(ring):
    """File name from the settings that are not the default."""
    parts = []
    for f in fields(ring):
        value = getattr(ring, f.name)
        if f.name in ("save", "extra", "files") or value == getattr(Ring(), f.name):
            continue
        parts.append("layout" if f.name == "layout" else f"{f.name}={value}")
    if ring.extra:      # Noisy runs differ only in these
        parts.append(f"extra={zlib.crc32(repr((ring.extra, ring.files)).encode()):08x}")
    return re.sub(r"[^\w.=+-]+", "_", "__".join(parts) or "default") + ".vcd"


def write_vcd(path, names, wave):
    """Waves as real numbers in a VCD file. Device values such as @n.x[sid] are left out."""
    columns = [(i, n) for i, n in enumerate(names, 1) if not n.startswith("@")]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as f:
        f.write("$timescale 1fs $end\n$scope module ring $end\n")
        f.writelines(f"$var real 64 s{i} {n} $end\n" for i, n in columns)
        f.write("$upscope $end\n$enddefinitions $end\n")
        for row in wave:
            f.write(f"#{row[0] * 1000:.0f}\n" + "".join(f"r{row[i]:.5g} s{i}\n" for i, _ in columns))


def simulate(ring):
    """Returns an array with one row per time step: time in ps, ak, then ring.save.

    Raises RuntimeError if ngspice fails, does not converge or stops early.
    """
    waves, columns = os.environ.get("WAVES") == "yes", 2 + len(ring.save)
    if waves:
        more = ("start_a", "start_b", "bk", "winner", *(f"q{i}" for i in range(ring.counter_bits)))
        ring = replace(ring, save=(*ring.save, *(n for n in more if n not in ring.save)))
    folder = Path(tempfile.mkdtemp(prefix="ring_"))
    try:
        (folder / ".spiceinit").write_text(
            f"set ngbehavior=hsa\nset num_threads=1\nosdi '{TOOLS.resolve()}/psp103.osdi'\n")
        for name, content in ring.files.items():
            (folder / name).write_text(content)
        lines = netlist(ring, mismatch_cells(folder) if ring.seed else CELLS)
        names = " ".join(vector(n) for n in ("ak", *ring.save))
        control = [".control", "set wr_singlescale", "set noaskquit"]
        if ring.seed:
            control += [f"setseed {ring.seed}", "reset"]
        control += ["run", f"wrdata out.dat {names}", "quit", ".endc", ".end"]
        (folder / "ring.sp").write_text("\n".join(lines + control) + "\n")
        r = subprocess.run(["ngspice", "-b", "ring.sp"], cwd=folder, capture_output=True,
                           text=True, timeout=900)
        data = folder / "out.dat"
        if not data.exists():
            raise RuntimeError(f"ngspice gave no result:\n{(r.stdout + r.stderr)[-2000:]}")
        wave = np.loadtxt(data, ndmin=2)
        wave[:, 0] *= 1e12
        if waves:
            write_vcd(WAVES / wave_name(ring), ("ak", *ring.save), wave)
        stop = 1000 + ring.laps * ring.lap_guess_ns * 1000
        if wave[-1, 0] < stop - 50:
            raise RuntimeError(f"ngspice stopped at {wave[-1, 0]:.0f} of {stop:.0f} ps:\n"
                               f"{(r.stdout + r.stderr)[-2000:]}")
        return wave[:, :columns]
    finally:
        shutil.rmtree(folder)


def crossings(wave, column, level):
    """Times of the rising and of the falling crossings of a level, in ps."""
    t, v = wave[:, 0], wave[:, column] - level
    up = np.flatnonzero((v[:-1] < 0) & (v[1:] >= 0))
    down = np.flatnonzero((v[:-1] >= 0) & (v[1:] < 0))

    def at(i):
        return t[i] + (t[i + 1] - t[i]) * v[i] / (v[i] - v[i + 1])
    return at(up), at(down)


def gaps(ring, wave):
    """Width of each low pulse on ak and the lap times, both in ps."""
    rise, fall = crossings(wave, 1, ring.vdd / 2)
    fall = fall[fall > 1000]
    rise = rise[rise > fall[0]] if len(fall) else rise[:0]
    n = min(len(fall), len(rise))
    return rise[:n] - fall[:n], np.diff(fall)


def drift(ring):
    """(drift in ps per lap, lap time in ps), from the last two full laps."""
    low, lap = gaps(ring, simulate(ring))
    if len(low) < 2:
        raise RuntimeError(f"only {len(low)} laps in the simulation")
    return float(low[-1] - low[-2]), float(lap[-1])
