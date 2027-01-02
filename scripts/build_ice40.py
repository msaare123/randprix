# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Builds the design for the iCE40UP5K board of the Tiny Tapeout demo board.

Result: runs/ice40/build/randprix.bin. Needs yosys, nextpnr-ice40 and icepack.

Synthesis is the usual one. Then every ring cell gets a fixed place, and after
routing the wires of the two halves of each ring must have the same delays.
"""
import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "runs/ice40/build"
TOOLS = ("https://raw.githubusercontent.com/TinyTapeout/tt-support-tools/"
         "18d837117bb87eb958fb0bd8702b498aed1652f7/fpga/")
TOP = "tt_um_msaare123_randprix"
# nextpnr would also put some ak and bk on global wires, which spoils the balance of
# the rings. So only these clocks get one: clk here, and the counters in racer.v
GLOBAL_CLK = ("  wire clk_global;\n  SB_GB clk_gb (.USER_SIGNAL_TO_GLOBAL_BUFFER(clk), "
              ".GLOBAL_BUFFER_OUTPUT(clk_global));\n")
CLOCK_MHZ = 4       # Gives the races of the slow ring time to end, see the architecture

# Half A goes up one column and half B down the next, so B is A turned by 180
# degrees. Column of half A and lowest row of each racer. Column 6 and 19 are RAM
RACERS = [(9, 4), (9, 14), (9, 24), (15, 14)]


def bel(name):
    """Place of a ring cell, or None for other cells."""
    m = re.search(r"g_racer\[(\d)\]\.racer_ch_inst\.racer_inst\.(.*)", name)
    if not m:
        return None
    x, y = RACERS[int(m[1])]
    if cell := re.fullmatch(r"g_half\[(\d)\]\.(?:start_inst|g_stage\[(\d+)\]\..*\.lut_inst)", m[2]):
        half, stage = int(cell[1]), int(cell[2]) + 1 if cell[2] else 0
        row = stage // 8
        return f"X{x + half}/Y{y + (1 - row if half else row)}/lc{stage % 8}"
    # The loads of ak and bk, beside the last tile of their half
    return {"bit_0_inst": f"X{x - 1}/Y{y + 1}/lc0", "winner_inst": f"X{x - 1}/Y{y + 1}/lc1",
            "dummy_bit_inst": f"X{x + 2}/Y{y}/lc0", "winner_dummy_inst": f"X{x + 2}/Y{y}/lc1"}.get(m[2])


def place(netlist):
    """Writes the places into the netlist. Returns the number of racers."""
    design = json.loads(netlist.read_text())
    places = {}
    for name, cell in design["modules"]["tt_fpga_top"]["cells"].items():
        if where := bel(name):
            cell["attributes"]["BEL"] = where
            places[name] = where
    racers = len({name.split("racer_inst")[0] for name in places})
    if not racers or len(places) != 36 * racers or len(set(places.values())) != len(places):
        sys.exit(f"{len(places)} ring cells for {racers} racers: synthesis has changed a ring")
    netlist.write_text(json.dumps(design))
    return racers


def check_wires(sdf, racers):
    """The wires of both halves must have the same delays. Not included are the branches to the
    first flip-flop and the winner LUT: no lap waits for them."""
    halves = {}
    for line in sdf.read_text().replace("\\", "").splitlines():
        m = re.search(r"INTERCONNECT (\S+)_LC/O (\S+)_LC/(\w+) \((\d+)", line)
        if m and "g_half" in m[1] and "g_half" in m[2] and bel(m[1]) and (end := bel(m[2])):
            racer, half = re.search(r"g_racer\[(\d)\].*g_half\[(\d)\]", m[1]).groups()
            # The same wire of the other half leads from the same lc to the same lc
            wire = m[1].split("g_half")[1][3:], end.split("/")[2], m[3]
            halves.setdefault((racer, half), {})[wire] = int(m[4])
    for racer in map(str, range(racers)):
        a, b = halves[racer, "0"], halves[racer, "1"]
        if len(a) != 31 or a != b:      # 15 stages with 2 inputs, and the start NAND
            sys.exit(f"racer {racer}: the wires of its halves differ: {set(a.items()) ^ set(b.items())}")


def run(*command):
    with open(OUT / f"{command[0]}.log", "w") as log:
        if subprocess.run([str(c) for c in command], stdout=log, stderr=subprocess.STDOUT, cwd=ROOT).returncode:
            sys.exit(f"{command[0]} failed, see {log.name}")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name in ("tt_fpga_top.v", "tt_fpga_fabricfoxv2.pcf"):
        if not (OUT / name).exists():
            with urllib.request.urlopen(TOOLS + name) as answer:
                (OUT / name).write_bytes(answer.read())
    board = (OUT / "tt_fpga_top.v").read_text().replace("__tt_um_placeholder", TOP)
    (OUT / "top.v").write_text(board.replace(".clk(clk)", ".clk(clk_global)").replace("endmodule", GLOBAL_CLK + "endmodule"))
    sources = [f"src/{s}" for s in re.findall(r'^    - "(.*\.v)"', (ROOT / "info.yaml").read_text(), re.M)]
    netlist, layout = OUT / "randprix.json", OUT / "randprix.asc"
    run("yosys", "-p", f"read_verilog -sv {OUT}/top.v {' '.join(sources)} macro/racer_ice40/racer.v; "
                       f"synth_ice40 -top tt_fpga_top -json {netlist}")
    racers = place(netlist)
    # It reports hold errors from the ring to clk, where the result is read only after the
    # ring has stopped. So they are allowed, and the speed is checked here
    run("nextpnr-ice40", "--up5k", "--package", "sg48", "--freq", CLOCK_MHZ, "--ignore-loops",
        "--timing-allow-fail", "--no-promote-globals", "--pcf", OUT / "tt_fpga_fabricfoxv2.pcf",
        "--json", netlist, "--asc", layout, "--sdf", OUT / "randprix.sdf")
    speeds = re.findall(r"Max frequency for clock.*", (OUT / "nextpnr-ice40.log").read_text())
    if not speeds or any("PASS" not in line for line in speeds):
        sys.exit("\n".join(["a clock is too slow:", *speeds]))
    check_wires(OUT / "randprix.sdf", racers)
    run("icepack", layout, OUT / "randprix.bin")
    print(f"{OUT / 'randprix.bin'}: {racers} racers, for a clock of {CLOCK_MHZ} MHz")


if __name__ == "__main__":
    main()
