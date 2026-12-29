# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Wires of a finished racer layout, for the SPICE netlist.

Reads the extracted netlist (SPEF) and gives every cell pin of the simulated
ring its own node. The nodes of one net are joined by the resistance of the
wire, with its capacitance to ground and to the neighbouring wires.

Wires that stand still during a race, such as sel, count as ground.
"""
import re
from functools import lru_cache
from pathlib import Path

LAYOUT = Path(__file__).resolve().parents[1] / "macro/racer/layout/racer.spef"

# Pin order in the SPICE library, without the supplies
PINS = {"inv_1": "Y A", "nand2_1": "Y A B", "nand2_2": "Y A B", "nand3_1": "Y A B C",
        "dfrbpq_1": "Q CLK D RESET_B"}
OUTPUTS = ("Y", "Q")

# Position of each cell of racer_half.v within its group of six
STAGES = {"coarse_inst": 0, "g_medium.medium_inst": 1, "choice_0_inst": 2, "choice_1_inst": 3,
          "inv_0_inst": 4, "inv_1_inst": 5}
OTHERS = {"winner_inst": "Xwa", "dummy_bit_inst": "Xfd", "dummy_inv_inst": "Xfe", "winner_dummy_inst": "Xwb"}


def spice_cell(inst):
    """Name in spice/ring.py of a cell of racer.v, or None if it is not simulated."""
    if inst in OTHERS:
        return OTHERS[inst]
    if m := re.fullmatch(r"g_count\[(\d+)\]\.(bit|inv)_inst", inst):
        return ("Xff" if m[2] == "bit" else "Xfi") + m[1]
    m = re.fullmatch(r"half_([ab])_inst\.(?:(start_inst)|g_group\[(\d)\]\.(.+))", inst)
    if not m:
        return None
    half, start, group, rest = m.groups()
    if start:
        return f"Xn{half}"
    stage = next(s for s in STAGES if rest.startswith(s))
    position = STAGES[stage]
    if group == "3" and position:       # The last group has no medium stage
        position -= 1
    cell = rest[len(stage):].split(".")[-1]
    if cell == "sel_inst":
        return None
    part = {"": "", "path_0_inst": "a", "path_1_inst": "b", "join_inst": "c"}[cell]
    return f"X{half}s{6 * int(group) + position}{part}"


@lru_cache
def read_spef(path):
    """[(name, total in fF, {node: (cell, pin)}, capacitors, resistors)] per net."""
    text = Path(path).read_text()
    size, unit = re.search(r"\*C_UNIT\s+(\S+)\s+(\w+)", text).groups()
    scale = float(size) * {"PF": 1000, "FF": 1}[unit.upper()]
    if not re.search(r"\*R_UNIT\s+1(\.0*)?\s+OHM", text):
        raise ValueError(f"{path}: resistances are not in ohm")
    names = {k: v.replace("\\", "") for k, v in re.findall(r"^(\*\d+) (\S+)$", text, re.M)}
    nets = []
    for net, total, body in re.findall(r"^\*D_NET (\S+) (\S+)\n(.*?)^\*END", text, re.M | re.S):
        conn, _, rest = body.partition("*CAP")
        caps, _, res = rest.partition("*RES")
        pins = {}
        for node in re.findall(r"^\*I (\S+)", conn, re.M):
            cell, pin = node.rsplit(":", 1)
            pins[node] = (names.get(cell, cell), pin)
        caps, res = ([line.split()[1:] for line in part.strip().split("\n") if line.strip()]
                     for part in (caps, res))
        nets.append((names.get(net, net), float(total) * scale, pins,
                     [(*c[:-1], float(c[-1]) * scale) for c in caps], [(a, b, float(r)) for a, b, r in res]))
    return nets


def connect(lines, path):
    """Splits the nets of the cell lines at the wires.

    Returns the cell lines with one node per pin, the wire lines, and
    {net: wire capacitance in fF}. The driver of a net keeps the net's name.
    """
    cells = {}          # {cell: [name, {pin: net}, end of the line]}
    for line in lines:
        name, *nets, vdd, vss, cell = line.split()
        pins = PINS[cell.removeprefix("sg13cmos5l_")].split()
        cells[name] = [dict(zip(pins, nets, strict=True)), f"{vdd} {vss} {cell}"]
    driven = {pins[p]: name for name, (pins, _) in cells.items() for p in pins if p in OUTPUTS}

    node, found, wires, total = {}, set(), [], {}
    extracted = read_spef(path)
    simulated = []
    for entry in extracted:
        ends = {n: (spice_cell(cell), pin) for n, (cell, pin) in entry[2].items()}
        ends = {n: end for n, end in ends.items() if end[0] in cells}
        nets = {cells[c][0][p] for c, p in ends.values()}
        moving = nets & set(driven)
        if not moving:
            continue        # A select, start or clear wire
        if len(nets) != 1:
            raise ValueError(f"{entry[0]} joins {sorted(nets)} in the layout")
        net = moving.pop()
        simulated.append((net, entry))
        total[net] = entry[1]
        inner = {n for c in entry[3] for n in c[:-1] if len(c) == 2} | {n for r in entry[4] for n in r[:2]}
        for i, n in enumerate(sorted(inner | set(ends))):
            node[n] = f"{net}_w{i}"
        for n, (cell, pin) in ends.items():
            found.add((cell, pin))
            if pin in OUTPUTS:
                node[n] = net
    # An output that drives nothing may have no wire at all
    loaded = {net for pins, _ in cells.values() for p, net in pins.items() if p not in OUTPUTS}
    missing = {(name, p) for name, (pins, _) in cells.items()
               for p, net in pins.items() if net in driven and net in loaded | set(total)} - found
    if missing:
        raise ValueError(f"pins without a wire: {sorted(missing)}")

    seen = set()
    for _, (_, _, ends, caps, res) in simulated:
        for *ends_of_cap, ff in caps:
            key = frozenset(ends_of_cap)
            if ff and (len(ends_of_cap) == 1 or key not in seen):       # Both nets list a coupling
                seen.add(key)
                a, b = (*(node.get(n, "0") for n in ends_of_cap), "0")[:2]
                if a != b:
                    wires.append(f"Cx{len(wires)} {a} {b} {ff:.5f}f")
        wires += [f"Rx{len(wires) + i} {node[a]} {node[b]} {ohm}" for i, (a, b, ohm) in enumerate(res)]
        for n, (cell, pin) in ends.items():
            cell = spice_cell(cell)
            if cell in cells and pin in cells[cell][0]:
                cells[cell][0][pin] = node[n]
    lines = [" ".join([name, *pins.values(), end]) for name, (pins, end) in cells.items()]
    return lines, wires, total
