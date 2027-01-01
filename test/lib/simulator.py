# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Builds a design with Verilator and runs its cocotb tests.

Verilator has no X. Every register starts with a random value instead, so a test
fails if the design depends on one that has no reset."""
import fcntl
import re
from importlib import import_module
from pathlib import Path
from zlib import crc32

from cocotb_tools import runner
from cocotb_tools.runner import get_results

OUT = Path(__file__).parents[1] / "out"     # Everything that the tests write
BUILDS = OUT / "sim_build"     # Kept, so that only what changed is compiled again
RANDOM_START = ["--x-initial", "unique", "--x-assign", "unique"]
RACER_SETTINGS = ["*_ps", "miss_*", "choice_fs", "seed", "*_laps", "win"]


class Verilator(runner.Verilator):
    """Tests read every signal, but write only some. If they could write all, as cocotb has it,
    Verilator would work out the whole design again at every step."""

    def _build_command(self):
        verilate, make = super()._build_command()
        verilate.remove("--public-flat-rw")
        return [verilate, [*make, "OPT_FAST=-O2", "OPT_GLOBAL=-O2"]]


def build(top, sources, name, writable=("*",), waves=False, **more):
    """The tests can write the signals `writable` of the top module, and the settings of the racers.
    Other processes wait for a build that is going on, and then find it finished."""
    folder = BUILDS / (name.replace(":", "_") + ("_waves" if waves else ""))
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _build(top, sources, folder, writable, waves, more)


def _build(top, sources, folder, writable, waves, more):
    access = folder / "access.vlt"
    text = "\n".join(['`verilator_config', 'public_flat_rd -module "*" -var "*"',
                      *(f'public_flat_rw -module "{top}" -var "{name}"' for name in writable),
                      *(f'public_flat_rw -module "racer" -var "{name}"' for name in RACER_SETTINGS)]) + "\n"
    if not access.exists() or access.read_text() != text:
        access.write_text(text)
    sim = Verilator()
    sim.build(sources=[access, *sources], hdl_toplevel=top, build_dir=folder, always=True, waves=waves,
              timescale=("1ns", "1ps"), **more,
              build_args=["--timing", "-O3", "-Wno-fatal", *RANDOM_START,
                          *(["--trace-fst"] if waves else [])])
    return sim


def tests(*modules):
    """The full names of all cocotb tests in these modules, but not of those they import."""
    return [test.fullname for module in map(import_module, modules) for item in vars(module).values()
            if hasattr(item, "generate_tests") and item.module == module.__name__ for test in item.generate_tests()]


def run(sim, test, folder, env=None):
    """Runs one test. pytest fails if it does, and shows what it printed."""
    seed = crc32(test.encode()) % 2**31 or 1        # Another start for every test, but always the same
    results = sim.test(
        hdl_toplevel=sim.hdl_toplevel, test_module=test.split(".")[0], build_dir=sim.build_dir, test_dir=folder,
        test_filter=f"^{re.escape(test)}$", extra_env=env or {}, waves=sim.waves,
        results_xml=str(Path(folder) / "results.xml"),      # Else all tests of a build share one
        test_args=["--trace-file", "tb.fst"] if sim.waves else [],
        plusargs=["+verilator+rand+reset+2", f"+verilator+seed+{seed}"])
    assert get_results(results) == (1, 0)
