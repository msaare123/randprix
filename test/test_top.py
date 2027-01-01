# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Every cocotb test of the whole chip is one pytest test here. With GATES=yes it
takes the netlist of `make chip` instead of the RTL.

With WAVES=yes, each test leaves a waveform tb.fst in its folder in test/out/waves:

    WAVES=yes make test top K="3-racers and startup"
"""
import os
import re
import sys
from functools import cache
from pathlib import Path

import pytest

HERE = Path(__file__).parent
ROOT = HERE.parent
GATES = os.environ.get("GATES") == "yes"
WAVES = os.environ.get("WAVES") == "yes"
PINS = ["clk", "rst_n", "ui_in", "scl", "sda"]
BENCH = [HERE / "randprix/racer_model.v", HERE / "top/tb.v"]

# The runner hands this path on to the simulation
sys.path[:0] = [str(HERE / "lib"), str(HERE / "top"), str(ROOT)]

import simulator  # noqa: E402

BUILDS = ["netlist"] if GATES else ["1-racers", "2-racers", "3-racers", "4-racers"]


# The flip-flops and latches of the library are primitives. Those flip-flops change at once, before
# the clock has gone through all buffers of its tree, and data would run through two of them on one
# edge. The latches would work, but slowly
CELLS = {
    "ihp_dff_r": """(output reg q, input v, clk, d, r, xcr);
    always @(posedge clk or posedge r) q <= !r && d;""",
    "ihp_latch_r": """(output reg q, input v, clk, d, r);
    always @* if (r) q = 1'b0; else if (clk) q = d;""",
    "ihp_latch": """(output reg q, input v, clk, d);
    always @* if (clk) q = d;"""}


def library(folder, cells):
    """A copy of the cells that works in Verilator, which leaves out timing checks. Their inputs
    go through these, so here they are connected directly."""
    def connect(wires):
        return wires[0] + "".join(f" assign delayed_{pin} = {pin};" for pin in re.findall(r"delayed_(\w+)", wires[1]))
    text, found = re.subn(r"wire (delayed_[^;]*);", connect, (folder / f"{cells}_stdcell.v").read_text())
    assert found, "no inputs like that in this library"
    primitives = (folder / f"{cells}_udp.v").read_text()
    for name, body in CELLS.items():
        primitives, replaced = re.subn(rf"primitive {name} \(.*?endprimitive", f"module {name} {body}\nendmodule",
                                       primitives, flags=re.S)
        assert replaced == 1, name
        text = text.replace(f"{name} (", f"{name} cell_inst (")      # A module needs a name, a primitive does not
    simulator.BUILDS.mkdir(parents=True, exist_ok=True)
    copy = simulator.BUILDS / f"{cells}.v"
    text = primitives + text
    if not copy.exists() or copy.read_text() != text:
        part = copy.with_suffix(f".{os.getpid()}")      # Several processes may do this at once
        part.write_text(text)
        part.replace(copy)
    return copy


@cache
def build(name):
    if GATES:
        pdk = os.environ.get("PDK", "ihp-sg13cmos5l")
        cells = pdk.removeprefix("ihp-")
        folder = Path(os.environ["PDK_ROOT"]) / pdk / "libs.ref"
        sources = [folder / f"{cells}_io/verilog/{cells}_io.v", library(folder / f"{cells}_stdcell/verilog", cells),
                   HERE / "gate_level_netlist.v"]
        options = {"defines": {"GL_TEST": 1, "FUNCTIONAL": 1, "SIM": 1}}
    else:
        listed = re.findall(r'^    - "(.*\.v)"', (ROOT / "info.yaml").read_text(), re.M)
        sources = [ROOT / "src" / source for source in listed if not source.startswith("..")]
        options = {"parameters": {"N_RACERS": int(name[0])}}
    return simulator.build("tb", [*sources, *BENCH], name, PINS, WAVES, **options)


MODULES = [path.stem for path in sorted((HERE / "top").glob("cocotb_*.py"))]


@pytest.mark.parametrize("name, test", [pytest.param(name, test, id=f"{name}-{test.split('.')[1]}")
                                        for name in BUILDS for test in simulator.tests(*MODULES)])
def test_top(name, test, tmp_path):
    if WAVES:
        tmp_path = simulator.OUT / "waves" / f"{name}-{test.split('.')[1]}".replace("/", "_")
        tmp_path.mkdir(parents=True, exist_ok=True)
    simulator.run(build(name), test, tmp_path)
