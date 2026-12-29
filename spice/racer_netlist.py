# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Compares the racer netlist in Verilog with the ring that SPICE simulates.

  python -m spice.racer_netlist                 macro/racer/*.v
  python -m spice.racer_netlist netlist.v ...   another netlist, such as the one after layout

Both must have the same cells with the same pins connected to each other. The
select inverters, the clear inverter and the buffer of `mon` exist only in
Verilog. They are counted, then replaced by constants or left out.

Needs yosys, but not ngspice or the PDK.
"""
import json
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from model.trim_dec import trim_dec
from spice.ring import CELL, Ring, ring_cells
from spice.wires import OUTPUTS, PINS

ROOT = Path(__file__).resolve().parents[1]
RTL = sorted((ROOT / "macro/racer").glob("*.v"))
COUNTER_BITS = 14

# Cells without signals, which the layout adds between the others
FILLERS = (CELL + "fill_", CELL + "decap_")
# Settings that together select both paths of every stage
TRIMS = [(0, 0, 0), (4, 3, 0xA15C), (-4, -3, 0x5EA3), (2, -1, 0xFFFF)]


def from_spice(trim):
    """[(cell, {pin: net})] of the simulated ring."""
    out = []
    for line in ring_cells(Ring(*trim, counter_bits=COUNTER_BITS))[0]:
        _, *nets, _, _, cell = line.split()
        cell = cell.removeprefix(CELL)
        nets = ["start" if n in ("start_a", "start_b") else n for n in nets]
        out.append((cell, dict(zip(PINS[cell].split(), nets, strict=True))))
    return out


def load(files):
    """Module `racer`, flattened by yosys: its ports and its cells."""
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "racer.json"
        script = "; ".join([f"read_verilog -lib {ROOT / 'scripts/cells_bb.v'}",
                            *(f"read_verilog {f}" for f in files),
                            "hierarchy -check -top racer", "proc", "flatten -noscopeinfo", f"write_json {out}"])
        r = subprocess.run(["yosys", "-q", "-p", script], capture_output=True, text=True)
        if r.returncode:
            raise ValueError(f"yosys failed:\n{r.stdout}{r.stderr}")
        module = json.loads(out.read_text())["modules"]["racer"]
    cells = []
    for name, c in module["cells"].items():
        if c["type"].startswith(FILLERS):
            continue
        if c["type"].startswith(CELL):
            pins = {p: bits[0] for p, bits in c["connections"].items() if p not in ("VDD", "VSS")}
            cells.append((c["type"].removeprefix(CELL), pins))
        elif c["type"] not in ("$and", "$reduce_and"):      # The _unused lines
            raise ValueError(f"{name} is a {c['type']}, not a library cell")
    return {p: d["bits"] for p, d in module["ports"].items()}, cells


def from_verilog(ports, cells, trim):
    """The same list as from_spice, with the select and clear signals resolved."""
    sel = trim_dec(*trim)
    names = {bit: "vdd" if sel >> i & 1 else "vss" for i, bit in enumerate(ports["sel"])}
    names |= {ports["start"][0]: "start", ports["winner"][0]: "winner", "0": "vss", "1": "vdd"}
    names |= {bit: f"q{i}" for i, bit in enumerate(ports["laps"])}
    clear, helpers = ports["clr"][0], Counter()
    ring = []
    for cell, pins in cells:
        source = pins.get("A")
        if cell.startswith("inv") and source in ports["sel"]:
            names[pins["Y"]] = "vss" if names[source] == "vdd" else "vdd"
            helpers["select"] += 1
        elif cell.startswith("inv") and source == clear:
            names[pins["Y"]] = "rstb"
            helpers["clear"] += 1
        elif cell == "buf_1" and pins == {"A": ports["laps"][7], "X": ports["mon"][0]}:
            helpers["mon"] += 1
        else:
            ring.append((cell, pins))
    if helpers != {"select": 30, "clear": 1, "mon": 1}:
        raise ValueError("expected 30 select inverters, 1 clear inverter and 1 mon buffer, "
                         f"found {dict(helpers)}")
    return [(cell, {p: names.get(n, n) for p, n in pins.items()}) for cell, pins in ring]


def signature(cells):
    """Describes the connections without internal net names.

    Every net starts as its name if it is a port, else as nothing. Each round
    adds what is connected to it. Equal circuits end with equal descriptions.
    """
    fixed = {"vdd", "vss", "start", "rstb", "winner", *(f"q{i}" for i in range(COUNTER_BITS))}
    net = {n: n if n in fixed else "" for _, pins in cells for n in pins.values()}
    for _ in range(len(cells)):
        seen = {n: [] for n in net}
        for cell, pins in cells:
            around = tuple((p, net[n]) for p, n in sorted(pins.items()))
            for p, n in pins.items():
                seen[n].append((cell, p, around))
        new = {n: str(hash((net[n], tuple(sorted(seen[n]))))) for n in net}
        done = len(set(new.values())) == len(set(net.values()))
        net = new
        if done:
            break
    return Counter((cell, tuple((p, net[n]) for p, n in sorted(pins.items()))) for cell, pins in cells)


def problems(files=RTL):
    """What differs from the simulated ring, as a list of texts. Empty if nothing does."""
    try:
        ports, cells = load(files)
        for trim in TRIMS:
            ours, simulated = from_verilog(ports, cells, trim), from_spice(trim)
            count, want = Counter(c for c, _ in ours), Counter(c for c, _ in simulated)
            if count != want:
                return [f"{c}: {count[c]} cells, simulated {want[c]}"
                        for c in sorted(count | want) if count[c] != want[c]]
            if signature(ours) != signature(simulated):
                return [f"same cells, but connected differently from the simulated ring at trim {trim}"]
            drivers = Counter(n for _, pins in ours for p, n in pins.items() if p in OUTPUTS)
            if max(drivers.values()) > 1:
                return ["a net has two drivers"]
    except ValueError as e:
        return [str(e)]
    return []


if __name__ == "__main__":
    found = problems([Path(a) for a in sys.argv[1:]] or RTL)
    print("\n".join(found) or "The racer netlist matches the simulated ring")
    sys.exit(bool(found))
