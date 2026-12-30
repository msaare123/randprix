# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""
Routes the racer so that half B has exactly the wires of half A.

The router of OpenROAD chooses the wires, in three runs:

    cross   ak                       bk becomes its image, turned by 180 degrees
    half    all wires of half A      half B gets their images
    rest    the rest                 counter, start and clear; these touch no ring node

The router keeps clear of finished wires because they are blockages in the
next run. LibreLane runs this file as the step Racer.Route. It starts itself
again with --child for every run, because each run deletes the other nets.

Shapes have two forms here:

    box     [layer, x1, y1, x2, y2], a rectangle of metal in nm
    Wire    a piece of a net as the DEF file gives it
"""
import json
import os
import re
import subprocess
import sys
from collections import namedtuple

import odb

MACRO_SIZE = 60480              # Edge of the macro in nm
LAYERS = ["Metal1", "Metal2", "Metal3"]
# Blocked in the run cross: ak passes the last inverters at the edge of the
# macro, not over their pins
INVERTER_PINS = ["Metal2", 0, 22680, 59200, 26460]
# Blocked in the run half: the other half stays free for the images
UPPER_HALF = [[layer, 0, MACRO_SIZE // 2, MACRO_SIZE, MACRO_SIZE] for layer in LAYERS]

# points: [x, y], or [x, y, extension] where the DEF gives the length of the wire end
# via:    name of the via at the last point, or None
# patch:  [x1, y1, x2, y2] of extra metal, relative to the last point, or None
Wire = namedtuple("Wire", "layer points via patch")


# Which net belongs to which run

def run_of(net):
    """The run that routes a net, or None if the net is an image of another."""
    if net == "ak":
        return "cross"
    if net in ("bk", "winner_dummy") or net.startswith("half_b_inst"):
        return None
    if net.startswith("sel["):
        return "half" if int(net[4:-1]) < 15 else None
    if net == "winner" or net.startswith("half_a_inst"):
        return "half"
    return "rest"


def image_name(net):
    """The net of half B that belongs to a net of half A."""
    if net.startswith("sel["):
        return f"sel[{int(net[4:-1]) + 15}]"
    if net == "ak":
        return "bk"
    if net == "winner":
        return "winner_dummy"
    return net.replace("half_a_inst", "half_b_inst")


def plain_name(net):
    return net.getName().replace("\\", "")


def signal_nets(block):
    return [net for net in block.getNets() if net.getSigType() not in ("POWER", "GROUND")]


# The turn by 180 degrees

def turn_box(box):
    layer, x1, y1, x2, y2 = box
    return [layer, MACRO_SIZE - x2, MACRO_SIZE - y2, MACRO_SIZE - x1, MACRO_SIZE - y1]


def turn_wire(wire):
    points = [[MACRO_SIZE - x, MACRO_SIZE - y, *extension] for x, y, *extension in wire.points]
    patch = wire.patch
    if patch:
        x1, y1, x2, y2 = patch
        patch = [-x2, -y2, -x1, -y1]
    return Wire(wire.layer, points, wire.via, patch)


# Reading the wires that the router has written

def read_wire(text):
    """One wire of a DEF file, such as `Metal2 ( 960 200 ) ( * 4200 0 ) Via2_YY`."""
    layer, rest = text.replace("TAPER ", "").strip().split(" ", 1)
    patch = re.search(r"RECT \( (-?\d+) (-?\d+) (-?\d+) (-?\d+) \)", rest)
    if patch:
        rest = rest.replace(patch.group(0), "")
        patch = [int(value) for value in patch.groups()]
    points = []
    for point in re.findall(r"\(([^)]*)\)", rest):
        x, y, *extension = point.split()
        # A star repeats the value of the point before
        x = points[-1][0] if x == "*" else int(x)
        y = points[-1][1] if y == "*" else int(y)
        points.append([x, y, *map(int, extension)])
    # Only the name of a via can be left
    via = re.sub(r"\([^)]*\)", "", rest).split()
    assert len(via) <= 1, text
    return Wire(layer, points, via[0] if via else None, patch)


def read_routes(path):
    """{net: [Wire]} from a DEF file."""
    text = open(path).read()
    nets = text[text.index("\nNETS"):]
    routes = {}
    for net in re.findall(r"^    - (.*?) ;$", nets, re.M | re.S):
        if "+ ROUTED" in net:
            name = net.split()[0].replace("\\", "")
            wires = net.split("+ ROUTED ")[1]
            routes[name] = [read_wire(text) for text in re.split(r"\s+NEW\s+", wires)]
    return routes


# Boxes that later runs must keep clear of

def via_boxes(via, x, y):
    """The metal of a via at x, y."""
    return [[box.getTechLayer().getName(), box.xMin() + x, box.yMin() + y, box.xMax() + x, box.yMax() + y]
            for box in via.getBoxes() if box.getTechLayer().getName() in LAYERS]


def segment_box(layer, half_width, start, end):
    """The metal between two points, a horizontal or vertical line."""
    (x1, y1, *extension_1), (x2, y2, *extension_2) = sorted([start, end], key=lambda point: point[:2])
    # A wire end sticks out by half the width, unless the DEF gives another value
    before = extension_1[0] if extension_1 else half_width
    after = extension_2[0] if extension_2 else half_width
    if y1 == y2:
        return [layer, x1 - before, y1 - half_width, x2 + after, y2 + half_width]
    return [layer, x1 - half_width, y1 - before, x2 + half_width, y2 + after]


def wire_boxes(tech, wire):
    """All metal of one wire."""
    half_width = tech.findLayer(wire.layer).getWidth() // 2
    boxes = [segment_box(wire.layer, half_width, start, end)
             for start, end in zip(wire.points, wire.points[1:])]
    x, y = wire.points[-1][:2]
    if wire.via:
        boxes += via_boxes(tech.findVia(wire.via), x, y)
    if wire.patch:
        x1, y1, x2, y2 = wire.patch
        boxes.append([wire.layer, x + x1, y + y1, x + x2, y + y2])
    return boxes


def power_via_boxes(block):
    """The Metal2 and Metal3 of the power vias."""
    boxes = []
    for net in block.getNets():
        for special_wire in net.getSWires():
            for shape in special_wire.getWires():
                if shape.isVia():
                    boxes += via_boxes(shape.getTechVia() or shape.getBlockVia(), *shape.getViaXY())
    return [box for box in boxes if box[0] != "Metal1"]


def rest_pin_boxes(block):
    """Metal2 above the cell pins that the run rest connects, with room for a via."""
    room = 100
    boxes = []
    for net in signal_nets(block):
        if run_of(plain_name(net)) == "rest":
            for pin in net.getITerms():
                box = pin.getBBox()
                boxes.append(["Metal2", box.xMin() - room, box.yMin() - room, box.xMax() + room, box.yMax() + room])
    return boxes


# The three runs

def run_router(input_db, run, blocked_file, folder):
    """Child process: routes the nets of one run and saves the wires."""
    from openroad import Design, Tech
    owner = Tech()              # Must outlive the design
    design = Design(owner)
    design.readDb(input_db)
    block = design.getBlock()
    for net in signal_nets(block):
        if run_of(plain_name(net)) != run:
            odb.dbNet.destroy(net)
    for layer, *box in json.load(open(blocked_file)):
        odb.dbObstruction.create(block, block.getTech().findLayer(layer), *box)
    design.evalTclString(f"""
        set_thread_count 8
        set_routing_layers -signal Metal2-Metal3 -clock Metal2-Metal3
        global_route -congestion_iterations 50 -allow_congestion
        detailed_route -droute_end_iter 15 -verbose 1 -output_drc {folder}/{run}.drc
        write_def {folder}/{run}.def""")
    errors = open(f"{folder}/{run}.drc").read()
    if errors.strip():
        sys.exit(f"run {run} has routing errors:\n{errors[:2000]}")


def start_run(run, blocked, input_db, folder):
    """Routes the nets of one run around the blocked boxes: {net: [Wire]}."""
    blocked_file = f"{folder}/{run}_blocked.json"
    with open(blocked_file, "w") as file:
        json.dump(blocked, file)
    subprocess.run(["openroad", "-exit", "-no_splash", "-python", os.path.abspath(__file__),
                    "--child", input_db, run, blocked_file, folder], check=True)
    return read_routes(f"{folder}/{run}.def")


def images(routes):
    """The wires of half B that belong to these wires of half A."""
    return {image_name(net): [turn_wire(wire) for wire in wires] for net, wires in routes.items()}


def with_images(boxes):
    return boxes + [turn_box(box) for box in boxes]


def draw(block, net, wires):
    """Puts finished wires into the design."""
    tech = block.getTech()
    encoder = odb.dbWireEncoder()
    encoder.begin(odb.dbWire.create(net))
    for wire in wires:
        encoder.newPath(tech.findLayer(wire.layer), "ROUTED")
        for point in wire.points:
            encoder.addPoint(*point)
        if wire.via:
            encoder.addTechVia(tech.findVia(wire.via))
        if wire.patch:
            encoder.addRect(*wire.patch)
    encoder.end()


def route(reader, input_db, folder):
    block = reader.block

    def boxes_of(routes):
        return [box for wires in routes.values() for wire in wires for box in wire_boxes(reader.tech, wire)]

    # The power vias have no image. Where an image would meet one, the wire of half A is blocked
    turned_vias = [turn_box(box) for box in power_via_boxes(block)]

    cross = start_run("cross", turned_vias + [INVERTER_PINS], input_db, folder)
    finished = with_images(boxes_of(cross))

    half = start_run("half", finished + turned_vias + rest_pin_boxes(block) + UPPER_HALF, input_db, folder)
    finished += with_images(boxes_of(half))

    rest = start_run("rest", finished, input_db, folder)

    routes = cross | images(cross) | half | images(half) | rest
    for net in signal_nets(block):
        draw(block, net, routes.pop(plain_name(net)))
    assert not routes, routes.keys()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        run_router(*sys.argv[2:])
    else:
        from reader import click, click_odb, lln_metric_i

        @click.command()
        @click.option("--folder", help="For the files of the three runs")
        @click_odb
        def main(reader, input_db, folder):
            route(reader, input_db, folder)     # Stops at any routing error
            lln_metric_i("route__drc_errors", 0)
        main()
