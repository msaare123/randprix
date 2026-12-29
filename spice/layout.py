# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Balance of the ring with the wires of a finished layout.

  python -m spice.layout [racer.spef]     by default the layout in macro/racer/layout

Simulates a perfectly matched ring with the extracted wires. The drift is then
the offset that the layout adds.
"""
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from spice.ring import Ring, drift, ring_cells
from spice.wires import LAYOUT, connect

CORNERS = {"typical": {}, "slow": dict(corner="ss", temp=125, vdd=1.08)}


def main(path=LAYOUT):
    lines, nodes, _ = ring_cells(Ring())
    caps = connect(lines, Path(path))[2]
    print(f"{sum(caps[n] for n in nodes) / len(nodes):.2f} fF of wire per node, "
          f"ak {caps['ak']:.2f}, bk {caps['bk']:.2f}, largest difference between the halves "
          f"{max(abs(caps[n] - caps['b' + n[1:]]) for n in nodes if n[0] == 'a'):.2f}")
    with ThreadPoolExecutor() as pool:
        rings = [Ring(layout=Path(path), **corner) for corner in CORNERS.values()]
        for name, (shift, lap) in zip(CORNERS, pool.map(drift, rings)):
            print(f"{name:8} drift {shift:+5.1f} ps per lap, lap {lap:.0f} ps")


if __name__ == "__main__":
    main(*sys.argv[1:])
