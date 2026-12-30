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

    1. place_half_a, place_beside_half_a    cells that have a twin at half B
    2. twin_name, turn                      the twins, at the turned places
    3. place_counter                        cells without a twin
    4. place_pins                           pins on the edge of the macro

LibreLane runs this file as the step Racer.Place, after its own placement,
which would turn single cells around.
"""
from collections import namedtuple

import odb
from reader import click, click_odb

# Sizes in nm. Cells stand in rows, and a row is divided into sites
MACRO_SIZE = 60480
ROW_HEIGHT = 3780
SITE_WIDTH = 480
ROWS = 14
SITES = 122
CORE_LEFT = 2 * SITE_WIDTH      # Empty margins around the rows
CORE_BOTTOM = ROW_HEIGHT

# Where a cell stands: row from the bottom, leftmost site, mirrored left to right
Place = namedtuple("Place", "row site flipped")

# The three rows of half A
UPPER, MIDDLE, LOWER = 6, 5, 4

# The trim stages of one group in racer_half.v, from left to right. Group g uses
# select bit first_sel + g * sel_step. path_1 is the generate block around
# path_1_inst in racer_stage.v; yosys adds genblk1 for every else
Stage = namedtuple("Stage", "name path_1 first_sel sel_step")
STAGES = [
    Stage("coarse_inst", "g_coarse", 0, 1),
    Stage("g_medium.medium_inst", "genblk1.g_medium", 4, 1),
    Stage("choice_0_inst", "genblk1.g_choice", 7, 2),
    Stage("choice_1_inst", "genblk1.g_choice", 8, 2),
]
STAGE_WIDTH = 7                 # In sites
INVERTERS_WIDTH = 3             # The two inverters after each group share these sites

# Row and site of counter bits 1 to 13. They go down from bit 0, back and forth
COUNTER = {
    2: (3, 28), 1: (3, 58),
    3: (2, 1), 4: (2, 31), 5: (2, 61), 6: (2, 91),
    10: (1, 1), 9: (1, 31), 8: (1, 61), 7: (1, 91),
    11: (0, 1), 12: (0, 31), 13: (0, 61),
}
FLIP_FLOP_WIDTH = 27            # In sites; the inverter of the bit follows

# Pins on the left and right edge: layer, x, y. The others are on the lower and upper edge
SIDE_PINS = {
    "winner": ("Metal3", 60280, 16800),
    "laps[0]": ("Metal3", 60280, 14280),
    "start": ("Metal3", 200, 30240),
    "clr": ("Metal3", 200, 15960),
}
PIN_HALF = 200                  # Half the edge of a pin, which is a square
PIN_DISTANCE = 2 * SITE_WIDTH   # Smallest distance between two pins on one edge


def place_half_a():
    """The ring cells of half A as {cell: Place}, and its select pins as {bit: site}."""
    half = "half_a_inst"
    cells = {f"{half}.start_inst": Place(MIDDLE, 0, True)}
    sel_sites = {}
    site = 4                    # The next free site, after the start NAND
    for g in range(4):
        group = f"{half}.g_group[{g}]"
        for stage in STAGES:
            if g == 3 and stage.name == "g_medium.medium_inst":
                continue        # The last group has no medium stage
            path_0 = Place(UPPER, site, True)
            path_1 = Place(LOWER, site, True)
            if stage.name == "coarse_inst":
                # More wire on path_1 makes the coarse step larger, on path_0 smaller.
                # So path_1 gets the upper row, which has the longer wire, and
                # path_0 moves two sites closer
                path_0 = Place(LOWER, site + 2, True)
                path_1 = Place(UPPER, site, True)
            name = f"{group}.{stage.name}"
            cells[f"{name}.path_0_inst"] = path_0
            cells[f"{name}.sel_inst"] = Place(MIDDLE, site, False)
            cells[f"{name}.join_inst"] = Place(MIDDLE, site + 3, True)
            cells[f"{name}.{stage.path_1}.path_1_inst"] = path_1
            sel_sites[stage.first_sel + g * stage.sel_step] = site + 1
            site += STAGE_WIDTH
        cells[f"{group}.inv_0_inst"] = Place(MIDDLE, site, False)
        cells[f"{group}.inv_1_inst"] = Place(UPPER, site, False)
        site += INVERTERS_WIDTH
    return cells, sel_sites


def place_beside_half_a():
    """The cells that load ak. Their twins are the dummies that load bk."""
    return {
        "g_count[0].bit_inst": Place(3, 95, False),
        "g_count[0].inv_inst": Place(3, 92, True),
        "winner_inst": Place(3, 89, True),
    }


def twin_name(cell):
    """The cell of half B that belongs to a cell of half A."""
    dummies = {
        "g_count[0].bit_inst": "dummy_bit_inst",
        "g_count[0].inv_inst": "dummy_inv_inst",
        "winner_inst": "winner_dummy_inst",
    }
    return dummies.get(cell) or cell.replace("half_a", "half_b")


def turn(place, width):
    """The place after a turn of the macro by 180 degrees, for a cell of this width in sites."""
    return Place(ROWS - 1 - place.row, SITES - place.site - width, not place.flipped)


def place_counter():
    """Counter bits 1 to 13, the clear inverter and the buffer of mon."""
    cells = {
        "clr_inst": Place(3, 20, False),
        "mon_inst": Place(0, 95, False),
    }
    for bit, (row, site) in COUNTER.items():
        cells[f"g_count[{bit}].bit_inst"] = Place(row, site, False)
        cells[f"g_count[{bit}].inv_inst"] = Place(row, site + FLIP_FLOP_WIDTH, False)
    return cells


def find_cell(reader, name):
    inst = reader.block.findInst(reader.escape_verilog_name(name))
    assert inst, f"no cell {name}"
    return inst


def width_in_sites(inst):
    return inst.getMaster().getWidth() // SITE_WIDTH


def put_cell(inst, place):
    assert 0 <= place.site <= SITES - width_in_sites(inst), inst.getName()
    if place.row % 2 == 0:
        orientation = "MY" if place.flipped else "R0"
    else:                       # Every second row stands upside down
        orientation = "R180" if place.flipped else "MX"
    inst.setOrient(orientation)
    inst.setLocation(CORE_LEFT + place.site * SITE_WIDTH, CORE_BOTTOM + place.row * ROW_HEIGHT)
    inst.setPlacementStatus("PLACED")


def place_pins(reader, sel_sites):
    """All signal pins as {name: (layer, x, y)}."""
    bottom = PIN_HALF
    top = MACRO_SIZE - PIN_HALF
    pins = {}
    # The select pins of half A are on the lower edge, those of half B turned on the upper
    for bit, site in sel_sites.items():
        x = CORE_LEFT + site * SITE_WIDTH
        pins[f"sel[{bit}]"] = ("Metal2", x, bottom)
        pins[f"sel[{bit + 15}]"] = ("Metal2", MACRO_SIZE - x, top)
    taken = {x for _, x, y in pins.values() if y == bottom}
    pins |= SIDE_PINS

    # The counter outputs go between the select pins of the lower edge, each to
    # the free place that is closest to its cell
    drivers = {f"laps[{bit}]": f"g_count[{bit}].inv_inst" for bit in range(1, 14)}
    drivers["mon"] = "mon_inst"
    for pin, cell in drivers.items():
        wanted = find_cell(reader, cell).getBBox().xMin()
        free = [x for x in range(1920, 59520, SITE_WIDTH)
                if all(abs(x - other) >= PIN_DISTANCE for other in taken)]
        x = min(free, key=lambda x: abs(x - wanted))
        taken.add(x)
        pins[pin] = ("Metal2", x, bottom)
    return pins


def put_pin(reader, name, layer, x, y):
    term = reader.block.findBTerm(name) or reader.block.findBTerm(reader.escape_verilog_name(name))
    for old in term.getBPins():
        odb.dbBPin.destroy(old)
    pin = odb.dbBPin.create(term)
    odb.dbBox.create(pin, reader.tech.findLayer(layer),
                     x - PIN_HALF, y - PIN_HALF, x + PIN_HALF, y + PIN_HALF)
    pin.setPlacementStatus("PLACED")


@click.command()
@click_odb
def main(reader):
    half_a, sel_sites = place_half_a()
    cells = half_a | place_beside_half_a()
    for name, place in list(cells.items()):
        twin = twin_name(name)
        cells[twin] = turn(place, width_in_sites(find_cell(reader, twin)))
    cells |= place_counter()

    for name, place in cells.items():
        put_cell(find_cell(reader, name), place)
    reader.design.evalTclString("check_placement -verbose")
    missing = {inst.getName().replace("\\", "") for inst in reader.block.getInsts()} - set(cells)
    assert not missing, missing

    for name, pin in place_pins(reader, sel_sites).items():
        put_pin(reader, name, *pin)


if __name__ == "__main__":
    main()
