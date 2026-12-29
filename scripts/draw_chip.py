# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Draws the finished chip from `make chip` and `make racer-gds` as one SVG.

  python3 scripts/draw_chip.py [output.svg]     by default docs/design/drawings/chip-layout.svg

Left the whole chip with every cell in the colour of its block, right one racer.
Synthesis keeps block names only on registers. Other logic gets the block that
it is connected to most, so its colour is a good guess and not exact.
"""
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CELL = "sg13cmos5l_"
# Block: (colour, label, pattern of the net names it drives)
BLOCKS = {
    "paddock": ("#4353c4", "Paddock", r"paddock"),
    "i2c": ("#4c9be8", "I2C and registers", r"i2c_"),
    "stats": ("#f2a541", "Statistics (gp_stats)", r"stats_inst"),
    "health": ("#e4572e", "Health tests and limits", r"health_gate|limits_inst"),
    "cal": ("#9b6bdf", "Tuner and calibration", r"tuner_inst|cal_ctrl"),
    "channel": ("#35b88a", "Racer control", r"racer_ch_inst"),
    "out": ("#f06ca8", "Sampling and output", r"shift_reg|sampler|combiner"),
}
EXTRA = {
    "hold": ("#5b6472", "Hold delay cells"),
    "clock": ("#e9e36b", "Clock tree"),
    "other": ("#98a2b3", "Other logic"),
}
HALVES = {"a": ("#ff7a59", "Half A"), "b": ("#4cc2ff", "Half B"), "counter": ("#8d97a8", "Lap counter")}


def cells(path):
    """[(name, cell, x, y, orientation)] in um, and the size of the chip."""
    text = Path(path).read_text()
    size = [int(v) / 1000 for v in re.search(r"DIEAREA \( 0 0 \) \( (\d+) (\d+) \)", text).groups()]
    found = re.findall(r"^\s+- (\S+) (\S+) .*?(?:PLACED|FIXED) \( (-?\d+) (-?\d+) \) (\w+)", text, re.M)
    return [(n.replace("\\", ""), c, int(x) / 1000, int(y) / 1000, o) for n, c, x, y, o in found], size


def widths(lef):
    return {n: float(w) for n, w in re.findall(r"^MACRO (\S+).*?SIZE\s+(\S+) BY", lef.read_text(), re.M | re.S)}


def blocks(netlist):
    """{cell name: block}, spread from the registers along the wires."""
    pins, nets, block = {}, {}, {}
    for cell, name, body in re.findall(r"^\s*(\w+)\s+(\\\S+|\w+)\s*\((.*?)\);", netlist.read_text(), re.M | re.S):
        if not cell.startswith(CELL):
            continue
        name = name.lstrip("\\")
        for pin, net in re.findall(r"\.(\w+)\s*\(([^()]+)\)", body):
            net = net.strip().lstrip("\\").strip()
            if pin in ("VPWR", "VGND", "VDD", "VSS", "CLK", "RESET_B"):
                continue
            pins.setdefault(name, []).append(net)
            nets.setdefault(net, []).append(name)
            if pin in ("Q", "Y", "X"):
                for key, (_, _, pattern) in BLOCKS.items():
                    if re.search(pattern, net):
                        block.setdefault(name, key)
    for _ in range(12):
        new = {}
        for name in pins.keys() - block.keys():
            votes = Counter()
            for net in pins[name]:
                if len(nets[net]) <= 12:        # Wide nets say little about a block
                    votes.update(block[o] for o in nets[net] if o in block)
            if votes:
                new[name] = max(sorted(votes), key=votes.get)
        block |= new
    return block


def rect(x, y, w, h, fill, more=""):
    return f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" fill="{fill}"{more}/>'


def text(x, y, content, size=13, fill="#dfe5ee", more=""):
    return f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}"{more}>{content}</text>'


def racer_part(name):
    if re.match(r"half_a|winner_inst|g_count\[0\]", name):
        return "a"
    if re.match(r"half_b|winner_dummy|dummy", name):
        return "b"
    return "counter"


def main(output):
    lef = next((Path.home() / ".cache/randprix-pdk").rglob("sg13cmos5l_stdcell.lef"))
    width = widths(lef)
    chip, (w, h) = cells(ROOT / "runs/chip/final/def/tt_um_msaare123_randprix.def")
    racer, (rw, rh) = cells(ROOT / "runs/racer/final/def/racer.def")
    block = blocks(ROOT / "test/gate_level_netlist.v")
    filler = re.compile(CELL + "(fill|decap)")

    def draw(items, x0, y0, scale, height, colour):
        out = []
        for name, cell, x, y, _ in items:
            if cell in width and not filler.match(cell):
                out.append(rect(x0 + x * scale, y0 + (height - y - 3.78) * scale, width[cell] * scale - 0.3,
                                3.78 * scale - 0.5, colour(name, cell)))
        return out

    count = Counter()

    def chip_colour(name, cell):
        kind = ("clock" if re.match(r"clk|delaybuf|.*clkbuf", name) or "lgcp" in cell else
                "hold" if name.startswith("hold") or "dlygate" in cell else block.get(name, "other"))
        count[kind] += width[cell] * 3.78
        return (BLOCKS | EXTRA)[kind][0]

    s, left, top, r = 2.0, 30, 92, 7.2
    right = left + w * s + 50
    total_w, total_h = right + rw * r + 30, top + h * s + 130
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total_w:.0f} {total_h:.0f}" '
           'font-family="Helvetica, Arial, sans-serif">', rect(0, 0, total_w, total_h, "#12161d"),
           text(left, 42, "Randprix, layout of the chip", 26, "#ffffff", ' font-weight="700"'),
           text(left, 70, f"{w:.0f} x {h:.0f} um, 2x2 tiles, every cell where it is placed", 14, "#aab4c3"),
           text(right, 70, f"One racer, {rw:.1f} x {rh:.1f} um: half B is half A turned by 180 degrees", 14, "#aab4c3"),
           rect(left, top, w * s, h * s, "#1b212b"), rect(right, top, rw * r, rh * r, "#1b212b")]
    out += draw(chip, left, top, s, h, chip_colour)

    def racer_colour(name, _):
        return HALVES[racer_part(name)][0]
    places = [(n, x, y) for n, c, x, y, _ in chip if c == "racer"]
    for i, (_, x, y) in enumerate(sorted(places, key=lambda p: p[1])):
        x, y = left + x * s, top + (h - y - rh) * s
        out += [rect(x, y, rw * s, rh * s, "#0c0f14", ' stroke="#ffffff" stroke-width="1.5"'),
                *draw(racer, x, y, s, rh, racer_colour),
                text(x, y - 6, f"Racer {i}", 14, "#ffffff", ' font-weight="700"')]
        if i == len(places) - 1:        # Lines to the enlarged racer
            out += [f'<path d="M{x + rw * s:.1f} {a:.1f}L{right:.1f} {b:.1f}" stroke="#ffffff" stroke-opacity=".45"/>'
                    for a, b in ((y, top), (y + rh * s, top + rh * r))]
    out += draw(racer, right, top, r, rh, racer_colour)
    out.append(f'<circle cx="{right + rw * r / 2:.1f}" cy="{top + rh * r / 2:.1f}" r="5" fill="#fff"/>')

    def legend(x, y, items, step):
        for i, (colour, label) in enumerate(items):
            a, b = x + i // 3 * step, y + i % 3 * 26
            out.extend([rect(a, b - 11, 14, 14, colour), text(a + 21, b + 1, label)])
    area = sum(count.values())
    legend(left, top + h * s + 38, [(c[0], c[1] + (f", {count[k] / area:.0%} of cell area" if k in ("hold", "clock") else ""))
                                       for k, c in (BLOCKS | EXTRA).items()], 270)
    legend(right, top + rh * r + 34, list(HALVES.values()), 200)
    out += [text(right + 130, top + rh * r + 35, "White dot: the centre of the turn", 13, "#aab4c3"),
            text(left, total_h - 14, "Logic without a name in the netlist is coloured by its connections, so block borders are "
                 "approximate. The shares leave out the racers.", 12, "#8d97a8"), "</svg>"]
    Path(output).write_text("\n".join(out) + "\n")


if __name__ == "__main__":
    main(*(sys.argv[1:] or [ROOT / "docs/design/drawings/chip-layout.svg"]))
