# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Connects racer_model.v to the Python mock ring, so both use the same values."""
from model.mock_ring import Racer
from model.params import PARAMS

RING = PARAMS["ring"]


def load(handle, racer: Racer, seed=1):
    """Gives a racer_model.v instance the values of a Racer. Also between races."""
    for name in ("offset_ps", "coarse_ps", "medium_ps", "noise_ps", "flicker_ps",
                 "lap_ps", "close_ps", "miss_laps"):
        getattr(handle, name).value = float(getattr(racer, name))
    for i, value in enumerate(racer.choice_ps):
        handle.choice_fs[i].value = round(1000 * value)
    handle.miss_bit.value = racer.miss_bit
    # Slower chips have slower counters too
    handle.ripple_ps.value = RING["ripple_ps"] * racer.lap_ps / RING["lap_ps"]["typical"]
    handle.seed.value = seed
