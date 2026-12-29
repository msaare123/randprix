# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Noise of the ring, from the foundry's own transistor model.

The model (PSP) knows the noise of every transistor at every moment. ngspice
does not use it in a transient simulation, so this module does it in two runs:

  quiet run   records the noise density `sid` of every ring transistor
  noisy run   injects random currents with exactly those densities

The result is the noise per lap: how much the gap between the edges changes at
random in one lap. No noise current is chosen by hand.

Flicker noise (`sfl`) changes slowly and is nearly constant during one race. It
is injected as one random constant per transistor, times the density at each
moment, and the result is a change of the mismatch from race to race. Real
switching transistors often have less flicker noise than this gives.
"""
import dataclasses

import numpy as np

from spice.ring import CELLS, Ring, gaps, ring_cells, simulate

DT_PS = 5.0         # Time between random values; an edge takes about ten times longer
PER_SOURCE = 20     # Signals per file source; ngspice crashes with a hundred


def cell_transistors():
    """{cell: (pins, [(name, type, drain, source)])} of the whole library."""
    cells, current = {}, None
    for line in CELLS.read_text().split("\n"):
        word = line.split()
        if line.lower().startswith(".subckt"):
            current = cells[word[1]] = (word[2:], [])
        elif line.startswith("X") and current:
            name, drain, _, source, _, kind = word[:6]
            current[1].append((name, kind, drain, source))
    return cells


def ring_transistors(ring):
    """(ngspice name, drain node, source node) of every transistor in the two halves."""
    library, out = cell_transistors(), []
    for line in ring_cells(ring)[0]:
        instance, *nodes, cell = line.split()
        if not (instance.startswith(("Xas", "Xbs")) or instance in ("Xna", "Xnb")):
            continue        # Counter, winner and dummies hang on the ring, but are not in it
        pins, transistors = library[cell]
        where = dict(zip(pins, nodes))
        for name, kind, drain, source in transistors:
            at = [where.get(n, f"{instance}.{n}") for n in (drain, source)]
            out.append((f"@n.{instance}.{name}.n{kind}".lower(), *at))
    return out


def noise_density(ring, kind="sid"):
    """Quiet run: (transistors, times in ps, density in A^2/Hz per time and transistor).

    kind is sid for thermal noise, or sfl for flicker noise at 1 Hz.
    """
    parts = ring_transistors(ring)
    wave = simulate(dataclasses.replace(ring, save=tuple(f"{p[0]}[{kind}]" for p in parts)))
    times = np.arange(0, wave[-1, 0], DT_PS)
    sid = np.stack([np.interp(times, wave[:, 0], wave[:, 2 + i]) for i in range(len(parts))], 1)
    return parts, times, sid


def thermal_currents(times, sid, rng):
    """Current of each transistor: a new random value every DT_PS."""
    # A one-sided density S, held for dt, is a variance of S / (2 dt)
    return rng.normal(size=sid.shape) * np.sqrt(sid / (2 * DT_PS * 1e-12))


def flicker_currents(times, sfl, rng):
    """Current of each transistor: one random constant, times its density."""
    # For S = sfl / f, the averages of two neighbouring races of any length
    # differ like two independent values with a variance of 2 ln 2 sfl
    return rng.normal(size=sfl.shape[1]) * np.sqrt(2 * np.log(2) * sfl)


def current_sources(parts, times, current):
    """(netlist lines, files): one current per ring node, the sum of its transistors.

    The currents come from files, because ngspice would restart its time step at
    every point of a pwl source and take four times longer.
    """
    nodes = {}
    for i, (_, drain, source) in enumerate(parts):
        for node, sign in ((drain, 1), (source, -1)):
            if node not in ("vdd", "vss"):
                nodes[node] = nodes.get(node, 0) + sign * current[:, i]
    lines, files, names = [], {}, list(nodes)
    for i in range(0, len(names), PER_SOURCE):
        group = names[i:i + PER_SOURCE]
        table = np.column_stack([times * 1e-12] + [nodes[n] for n in group])
        files[f"noise{i}.txt"] = "\n".join(" ".join(f"{x:.6g}" for x in row) for row in table) + "\n"
        lines += [f"Anoise{i} %i([{' '.join(group)}]) noise{i}",
                  f".model noise{i} filesource (file=\"noise{i}.txt\""
                  f" amploffset=[{' '.join('0' for _ in group)}]"
                  f" amplscale=[{' '.join('1' for _ in group)}]"
                  " timeoffset=0 timescale=1 timerelative=false amplstep=false)"]
    return lines, files


def gap_steps(ring, quiet, seed, currents=thermal_currents):
    """Change of the gap in each lap of one noisy run, in ps."""
    parts, times, density = quiet
    current = currents(times, density, np.random.default_rng(seed))
    lines, files = current_sources(parts, times, current)
    noisy = dataclasses.replace(ring, extra=[*ring.extra, *lines], files=files)
    low, _ = gaps(ring, simulate(noisy))
    return np.diff(low)
