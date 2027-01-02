# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Every cocotb test of every block is one pytest test here, for example

    python -m pytest test/test_blocks.py -k "stats and seed=1"
"""
import json
import re
import sys
from functools import cache
from pathlib import Path

import pytest

HERE = Path(__file__).parent
ROOT = HERE.parent
MODEL = HERE / "randprix/racer_model.v"
QUICK = HERE / "randprix/racer_quick.v"
CHANNEL = ["randprix/gp_racer_ch.v", "randprix/gp_trim_dec.v", "randprix/gp_stop_det.v",
           "randprix/gp_race_ctrl.v", MODEL]
CORE = ["randprix/gp_trng_core.v", "randprix/gp_sampler.v", "randprix/gp_shift_reg.v", "randprix/gp_byte_fifo.v",
        "randprix/gp_lap_timer.v", "randprix/gp_i2c_regs.v",
        "randprix/gp_stats.v", "randprix/gp_limits.v", "randprix/gp_health_gate.v",
        "randprix/gp_combiner.v", "randprix/gp_tuner.v", "randprix/gp_cal_ctrl.v",
        "common/sync_2ff.v", *CHANNEL]
QUICK_CORE = [*CORE[:-1], QUICK]

# The runner hands this path on to the simulation
sys.path[:0] = [str(HERE / folder) for folder in ("lib", "common", "randprix")] + [str(ROOT)]

import simulator  # noqa: E402

# Test folder, and block: top module, sources and parameters. Text after a colon
# tells builds of one block apart
BLOCKS = {
    "common/i2c_slave": ("i2c_slave", ["common/i2c_slave.v", "common/sync_2ff.v"],
                         {"N_DEV": 2, "ADDR_HIGH": 0b01011_01010}),
    "common/i2c_slave:1": ("i2c_slave", ["common/i2c_slave.v", "common/sync_2ff.v"]),
    "randprix/racer_model": ("racer", [MODEL]),
    "randprix/trim_dec": ("gp_trim_dec", ["randprix/gp_trim_dec.v"]),
    "randprix/stop_det": ("gp_stop_det", ["randprix/gp_stop_det.v"]),
    "randprix/race_ctrl": ("gp_race_ctrl", ["randprix/gp_race_ctrl.v"]),
    "randprix/shift_reg": ("gp_shift_reg", ["randprix/gp_shift_reg.v"]),
    "randprix/byte_fifo": ("gp_byte_fifo", ["randprix/gp_byte_fifo.v"]),
    "randprix/lap_timer": ("gp_lap_timer", ["randprix/gp_lap_timer.v", "common/sync_2ff.v"]),
    "randprix/stats": ("gp_stats", ["randprix/gp_stats.v"]),
    "randprix/limits": ("gp_limits", ["randprix/gp_limits.v"]),
    "randprix/health_gate": ("gp_health_gate", ["randprix/gp_health_gate.v"]),
    "randprix/combiner": ("gp_combiner", ["randprix/gp_combiner.v"]),
    "randprix/combiner:1": ("gp_combiner", ["randprix/gp_combiner.v"], {"N_RACERS": 1}),
    "randprix/combiner:2": ("gp_combiner", ["randprix/gp_combiner.v"], {"N_RACERS": 2}),
    "randprix/combiner:4": ("gp_combiner", ["randprix/gp_combiner.v"], {"N_RACERS": 4}),
    "randprix/combiner:2of2": ("gp_combiner", ["randprix/gp_combiner.v"], {"N_RACERS": 2, "MIN_USABLE": 2}),
    "randprix/tuner": ("gp_tuner", ["randprix/gp_tuner.v"]),
    "randprix/cal_ctrl": ("gp_cal_ctrl", ["randprix/gp_cal_ctrl.v"]),
    "randprix/cal_ctrl:1": ("gp_cal_ctrl", ["randprix/gp_cal_ctrl.v"], {"N_RACERS": 1}),
    "randprix/cal_ctrl:2": ("gp_cal_ctrl", ["randprix/gp_cal_ctrl.v"], {"N_RACERS": 2}),
    "randprix/cal_ctrl:4": ("gp_cal_ctrl", ["randprix/gp_cal_ctrl.v"], {"N_RACERS": 4}),
    "randprix/i2c_regs": ("gp_i2c_regs", ["randprix/gp_i2c_regs.v"]),
    "randprix/i2c_regs:1": ("gp_i2c_regs", ["randprix/gp_i2c_regs.v"], {"N_RACERS": 1}),
    "randprix/i2c_regs:2": ("gp_i2c_regs", ["randprix/gp_i2c_regs.v"], {"N_RACERS": 2}),
    "randprix/i2c_regs:4": ("gp_i2c_regs", ["randprix/gp_i2c_regs.v"], {"N_RACERS": 4}),
    "randprix/i2c_chain": ("i2c_chain", [HERE / "randprix/i2c_chain.v", "common/i2c_slave.v",
                                         "common/sync_2ff.v", "randprix/gp_i2c_regs.v",
                                         "randprix/gp_shift_reg.v", "randprix/gp_byte_fifo.v"]),
    "randprix/racer_ch": ("gp_racer_ch", CHANNEL),
    "randprix/racer_ice40": ("gp_racer_ch", [*CHANNEL[:-1], ROOT / "macro/racer_ice40/racer.v",
                                             HERE / "randprix/ice40_cells.v"]),
    "randprix/trng_core": ("gp_trng_core", CORE),
    "randprix/trng_core:1": ("gp_trng_core", CORE, {"N_RACERS": 1}),
    "randprix/trng_core:2": ("gp_trng_core", CORE, {"N_RACERS": 2}),
    "randprix/trng_core:4": ("gp_trng_core", CORE, {"N_RACERS": 4}),
    "randprix/trng_gates": ("gp_trng_core", QUICK_CORE),
    "randprix/trng_gates:1": ("gp_trng_core", QUICK_CORE, {"N_RACERS": 1}),
    "randprix/trng_gates:2": ("gp_trng_core", QUICK_CORE, {"N_RACERS": 2}),
    "randprix/trng_gates:4": ("gp_trng_core", QUICK_CORE, {"N_RACERS": 4}),
    "randprix/trng_gates:2of3": ("gp_trng_core", QUICK_CORE, {"MIN_USABLE": 2}),
}

# These import their helpers from the tests of another block
for name, (top, sources, *parameters) in [*BLOCKS.items()]:
    if name.startswith("randprix/trng_gates"):
        BLOCKS[name.replace("gates", "cal")] = (top, sources, *parameters)
del BLOCKS["randprix/trng_cal:2of3"]

# Some builds run only the tests that match this. What they leave out does not
# depend on the parameters
ONLY = {"randprix/trng_gates:2of3": "output|alarm",
        "randprix/trng_core": "^(?!.*balance)",
        "randprix/trng_core:1": "^(?!.*balance)",       # In test_balance
        "randprix/trng_core:2": "^(?!.*balance)",
        "randprix/trng_core:4": "^(?!.*balance)",
        "common/i2c_slave:1": "^(?!.*(khz=100|stuck))"}


@cache
def build(block):
    top, sources, parameters = (*BLOCKS[block], {})[:3]
    return simulator.build(top, [ROOT / "src" / s for s in sources], block, parameters=parameters)


def cases(block):
    names = simulator.tests("cocotb_" + Path(block).name.split(":")[0])
    return [name for name in names if re.search(ONLY.get(block, ""), name)]


@pytest.mark.parametrize("block, test", [pytest.param(block, test, id=f"{block}-{test.split('.')[1]}")
                                         for block in BLOCKS for test in cases(block)])
def test_block(block, test, tmp_path):
    simulator.run(build(block), test, tmp_path)


def test_balance(tmp_path):
    """Over 100,000 races laps[1] is balanced. laps[0] is not, because the last
    lap is sometimes lost."""
    counts = []
    for test in simulator.tests("cocotb_trng_core"):
        if "balance" in test:
            simulator.run(build("randprix/trng_core:1"), test, tmp_path)
            counts.append(json.loads((tmp_path / "balance.json").read_text()))
    bits, ones, low = map(sum, zip(*counts))
    print(f"laps[1]: {ones / bits:.4f}, laps[0]: {low / bits:.4f}")
    assert bits == 100_000
    assert 0.495 < ones / bits < 0.505
    assert not 0.495 < low / bits < 0.505


def test_model_has_the_ports_of_the_racer():
    def ports(path):
        return re.findall(r"^\s*(input|output)\s+wire\s*(\[[^\]]*\])?\s*(\w+)", path.read_text(), re.M)
    assert len(ports(MODEL)) == 6
    assert ports(MODEL) == ports(QUICK) == ports(ROOT / "macro/racer/racer.v") \
        == ports(ROOT / "macro/racer_ice40/racer.v")
