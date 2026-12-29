# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""
Puts every cell and pin of the racer in its place.

Half B is half A turned by 180 degrees around the centre of the macro. A turn
is better than a mirror image: ak and bk can both cross the centre line, each
at its own place, without meeting their own image.

    row 13..11  empty
    row 10      dummy flip-flop and inverters        half B, runs right to left
    row 9..7    stages of half B                     <-------------------------
    row 6..4    stages of half A                     ------------------------->
    row 3       counter bit 0, winner inverter       half A, runs left to right
    row 3..0    counter bits 1 to 13

One stage takes three rows: path_0 above, sel and join in the middle, path_1
below. In coarse stages path_0 and path_1 change places. LibreLane runs this file as the step Racer.Place, after its own
placement, which would turn single cells around.
"""
import odb
from reader import click, click_odb

ROWS = 14
SITES = 122
STAGE = 7           # Width of a stage in sites
# Stages of one group of racer_half.v. Two inverters follow them
GROUP = ["coarse_inst", "g_medium.medium_inst", "choice_0_inst", "choice_1_inst"]
SEL = {"coarse_inst": lambda g: g, "g_medium.medium_inst": lambda g: 4 + g,
       "choice_0_inst": lambda g: 7 + 2 * g, "choice_1_inst": lambda g: 8 + 2 * g}
# Generate block of path_1 in racer_stage.v; yosys adds genblk1 for every else
PATH_1 = {"coarse_inst": "g_coarse", "g_medium.medium_inst": "genblk1.g_medium",
          "choice_0_inst": "genblk1.g_choice", "choice_1_inst": "genblk1.g_choice"}


def half_a():
    """{cell: (row, first site, flipped)} and {sel bit: site of its pin}."""
    h = "half_a_inst"
    cells, pins, x = {f"{h}.start_inst": (5, 0, True)}, {}, 4
    for g in range(4):
        for stage in GROUP:
            if g == 3 and "medium" in stage:
                continue
            s = f"{h}.g_group[{g}].{stage}"
            # More wire on path_1 makes the coarse step larger, on path_0 smaller.
            # The upper row has the longer wire, and a shift brings path_0 closer
            row_0, row_1, shift = (4, 6, 2) if stage == "coarse_inst" else (6, 4, 0)
            cells[f"{s}.path_0_inst"] = (row_0, x + shift, True)
            cells[f"{s}.sel_inst"] = (5, x, False)
            cells[f"{s}.join_inst"] = (5, x + 3, True)
            cells[f"{s}.{PATH_1[stage]}.path_1_inst"] = (row_1, x, True)
            pins[SEL[stage](g)] = x + 1
            x += STAGE
        cells[f"{h}.g_group[{g}].inv_0_inst"] = (5, x, False)
        cells[f"{h}.g_group[{g}].inv_1_inst"] = (6, x, False)
        x += 3
    return cells, pins


def placement():
    """The same for the whole macro, and the pins as {name: (layer, x, y)} in nm."""
    cells, sel = half_a()
    cells |= {"g_count[0].bit_inst": (3, 95, False), "g_count[0].inv_inst": (3, 92, True),
              "winner_inst": (3, 89, True)}
    image = {"g_count[0].bit_inst": "dummy_bit_inst", "g_count[0].inv_inst": "dummy_inv_inst",
             "winner_inst": "winner_dummy_inst"}
    turned = {image.get(n) or n.replace("half_a", "half_b"): n for n in cells}
    # Counter bits 1 to 13 go down the rows from bit 0, back and forth
    slots = [(3, 58), (3, 28)] + [(r, 1 + 30 * c) for r, cs in ((2, range(4)), (1, range(3, -1, -1)),
                                                               (0, range(3))) for c in cs]
    for i, (row, x) in enumerate(slots, 1):
        cells[f"g_count[{i}].bit_inst"] = (row, x, False)
        cells[f"g_count[{i}].inv_inst"] = (row, x + 27, False)
    cells["clr_inst"] = (3, 20, False)
    cells["mon_inst"] = (0, 95, False)
    pins = {}
    for i, site in sel.items():
        x = 960 + 480 * site
        pins[f"sel[{i}]"] = ("Metal2", x, 200)
        pins[f"sel[{i + 15}]"] = ("Metal2", 60480 - x, 60280)
    return cells, turned, pins


OTHER_PINS = {"winner": ("Metal3", 60280, 16800), "laps[0]": ("Metal3", 60280, 14280),
              "start": ("Metal3", 200, 30240), "clr": ("Metal3", 200, 15960)}


@click.command()
@click_odb
def main(reader):
    block = reader.block
    cells, turned, pins = placement()

    def put(name, row, x, flipped, turn=False):
        inst = block.findInst(reader.escape_verilog_name(name))
        assert inst, f"no cell {name}"
        width = inst.getMaster().getWidth() // 480
        if turn:
            row, x = ROWS - 1 - row, SITES - x - width
            flipped = not flipped       # A turn also flips the cell sideways
        assert 0 <= x <= SITES - width, name
        # Every second row stands upside down
        inst.setOrient({(0, False): "R0", (0, True): "MY", (1, False): "MX", (1, True): "R180"}[row % 2, flipped])
        inst.setLocation(960 + 480 * x, 3780 * (row + 1))
        inst.setPlacementStatus("PLACED")

    for name, where in cells.items():
        put(name, *where)
    for name, original in turned.items():
        put(name, *cells[original], turn=True)
    reader.design.evalTclString("check_placement -verbose")
    missing = {i.getName().replace("\\", "") for i in block.getInsts()} - set(cells) - set(turned)
    assert not missing, missing

    # Counter outputs between the sel pins on the lower edge
    taken = {x for _, x, y in pins.values() if y == 200}
    pins |= OTHER_PINS
    wanted = {f"laps[{i}]": block.findInst(f"g_count\\[{i}\\].inv_inst").getBBox().xMin() for i in range(1, 14)}
    wanted["mon"] = block.findInst("mon_inst").getBBox().xMin()
    for name, x in wanted.items():
        free = (t for t in range(1920, 59520, 480) if all(abs(t - u) >= 960 for u in taken))
        x = min(free, key=lambda t: abs(t - x))
        taken.add(x)
        pins[name] = ("Metal2", x, 200)
    for name, (layer, x, y) in pins.items():
        term = block.findBTerm(name) or block.findBTerm(reader.escape_verilog_name(name))
        for old in term.getBPins():
            odb.dbBPin.destroy(old)
        pin = odb.dbBPin.create(term)
        odb.dbBox.create(pin, reader.tech.findLayer(layer), x - 200, y - 200, x + 200, y + 200)
        pin.setPlacementStatus("PLACED")


if __name__ == "__main__":
    main()
