# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""
Routes the racer so that half B has exactly the wires of half A.

    1. ak                       bk becomes its image, turned by 180 degrees
    2. all wires of half A      half B gets their images
    3. the rest                 counter, start and clear; these touch no ring node

The router keeps clear of finished wires because they are blockages in the
next run. LibreLane runs this file as the step Racer.Route.
"""
import json
import os
import re
import subprocess
import sys

import odb

SIZE = 60480        # Edge of the macro in nm
LAYERS = ["Metal1", "Metal2", "Metal3"]
# ak passes the last inverters at the edge of the macro, not over their pins
PINS = ["Metal2", 0, 22680, 59200, 26460]


def image_name(net):
    """Net of half B that belongs to a net of half A."""
    if net.startswith("sel["):
        return f"sel[{int(net[4:-1]) + 15}]"
    return {"ak": "bk", "winner": "winner_dummy"}.get(net) or net.replace("half_a_inst", "half_b_inst")


def kind(net):
    """Routing run of a net, or None if it is an image."""
    if net == "ak":
        return "cross"
    if net == "winner" or net.startswith("half_a_inst") or re.fullmatch(r"sel\[(\d|1[0-4])\]", net):
        return "half"
    if net in ("bk", "winner_dummy") or net.startswith(("half_b_inst", "sel[")):
        return None
    return "rest"


def turn(box):
    layer, x1, y1, x2, y2 = box
    return [layer, SIZE - x2, SIZE - y2, SIZE - x1, SIZE - y1]


def turn_route(items):
    """Turns the wires of one net: lists of layer, points, and via or patch."""
    out = []
    for layer, points, via, patch in items:
        out.append([layer, [[SIZE - x, SIZE - y, *ext] for x, y, *ext in points], via,
                    patch and [-patch[2], -patch[3], -patch[0], -patch[1]]])
    return out


def read_routes(path):
    """{net: wires} from a DEF file."""
    text = open(path).read()
    routes = {}
    for net in re.findall(r"^    - (.*?) ;$", text[text.index("\nNETS"):], re.M | re.S):
        if "+ ROUTED" not in net:
            continue
        items = []
        for part in re.split(r"\s+NEW\s+", net.split("+ ROUTED ")[1]):
            words = part.replace("TAPER ", "").strip()
            layer, words = words.split(" ", 1)
            patch = re.search(r"RECT \( (-?\d+) (-?\d+) (-?\d+) (-?\d+) \)", words)
            if patch:
                words = words.replace(patch.group(0), "")
            points = []
            for xy in re.findall(r"\(([^)]*)\)", words):
                x, y, *ext = xy.split()
                points.append([points[-1][0] if x == "*" else int(x),
                               points[-1][1] if y == "*" else int(y), *map(int, ext)])
            rest = re.sub(r"\([^)]*\)", "", words).split()
            assert len(rest) <= 1, part
            items.append([layer, points, rest[0] if rest else None,
                          patch and [int(v) for v in patch.groups()]])
        routes[net.split()[0].replace("\\", "")] = items
    return routes


def via_boxes(via, x, y):
    return [[b.getTechLayer().getName(), b.xMin() + x, b.yMin() + y, b.xMax() + x, b.yMax() + y]
            for b in via.getBoxes() if b.getTechLayer().getName() in LAYERS]


def boxes_of(tech, items):
    """Metal boxes of the wires of one net."""
    out = []
    for layer, points, via, patch in items:
        half = tech.findLayer(layer).getWidth() // 2
        for (x1, y1, *e1), (x2, y2, *e2) in zip(points, points[1:]):
            # A wire end sticks out by half the width, unless the DEF gives another value
            e1, e2 = (e[0] if e else half for e in (e1, e2))
            if (x1, y1) > (x2, y2):
                x1, y1, e1, x2, y2, e2 = x2, y2, e2, x1, y1, e1
            out.append([layer, x1 - e1, y1 - half, x2 + e2, y2 + half] if y1 == y2 else
                       [layer, x1 - half, y1 - e1, x2 + half, y2 + e2])
        x, y = points[-1][:2]
        if via:
            out += via_boxes(tech.findVia(via), x, y)
        if patch:
            out.append([layer, x + patch[0], y + patch[1], x + patch[2], y + patch[3]])
    return out


def power_boxes(block):
    """Metal2 and Metal3 boxes of the power vias."""
    return [b for net in block.getNets() for wire in net.getSWires() for shape in wire.getWires()
            if shape.isVia()
            for b in via_boxes(shape.getTechVia() or shape.getBlockVia(), *shape.getViaXY()) if b[0] != "Metal1"]


def later_pins(block):
    """Metal2 above the cell pins that run 3 connects, with room for a via."""
    boxes = [t.getBBox() for net in block.getNets() if net.getSigType() not in ("POWER", "GROUND")
             and kind(net.getName().replace("\\", "")) == "rest" for t in net.getITerms()]
    return [["Metal2", b.xMin() - 100, b.yMin() - 100, b.xMax() + 100, b.yMax() + 100] for b in boxes]


def run_router(db_in, run, blocked, folder):
    """Child process: routes the nets of one run and saves the wires."""
    from openroad import Design, Tech
    owner = Tech()      # Must outlive the design
    design = Design(owner)
    design.readDb(db_in)
    block = design.getBlock()
    for net in list(block.getNets()):
        if net.getSigType() not in ("POWER", "GROUND") and kind(net.getName().replace("\\", "")) != run:
            odb.dbNet.destroy(net)
    tech = block.getTech()
    for layer, *box in json.load(open(blocked)):
        odb.dbObstruction.create(block, tech.findLayer(layer), *box)
    design.evalTclString(f"""
        set_thread_count 8
        set_routing_layers -signal Metal2-Metal3 -clock Metal2-Metal3
        global_route -congestion_iterations 50 -allow_congestion
        detailed_route -droute_end_iter 15 -verbose 1 -output_drc {folder}/{run}.drc
        write_def {folder}/{run}.def""")
    errors = open(f"{folder}/{run}.drc").read()
    if errors.strip():
        sys.exit(f"run {run} has routing errors:\n{errors[:2000]}")


def draw(block, net, items):
    tech = block.getTech()
    encoder = odb.dbWireEncoder()
    encoder.begin(odb.dbWire.create(net))
    for layer, points, via, patch in items:
        encoder.newPath(tech.findLayer(layer), "ROUTED")
        for p in points:
            encoder.addPoint(*p)
        if via:
            encoder.addTechVia(tech.findVia(via))
        if patch:
            encoder.addRect(*patch)
    encoder.end()


def route(reader, input_db, folder):
    routes = {}
    # The power vias have no image, so their images are blocked instead
    vias = [turn(b) for b in power_boxes(reader.block)]
    blocked = []
    for run in ("cross", "half", "rest"):
        extra = {"cross": vias + [PINS], "rest": [],
                 # The other half stays free for the images
                 "half": vias + later_pins(reader.block) + [[layer, 0, SIZE // 2, SIZE, SIZE] for layer in LAYERS]}[run]
        json.dump(blocked + extra, open(f"{folder}/{run}_blocked.json", "w"))
        subprocess.run(["openroad", "-exit", "-no_splash", "-python", os.path.abspath(__file__), "--child", input_db, run,
                        f"{folder}/{run}_blocked.json", folder], check=True)
        new = read_routes(f"{folder}/{run}.def")
        boxes = [b for items in new.values() for b in boxes_of(reader.tech, items)]
        routes |= new
        if run != "rest":
            routes |= {image_name(n): turn_route(items) for n, items in new.items()}
            blocked += boxes + [turn(b) for b in boxes]
    for net in reader.block.getNets():
        name = net.getName().replace("\\", "")
        if net.getSigType() not in ("POWER", "GROUND"):
            draw(reader.block, net, routes.pop(name))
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
