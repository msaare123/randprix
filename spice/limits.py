# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0

import math
import tomllib
from pathlib import Path

LIMITS = tomllib.loads((Path(__file__).parent / "limits.toml").read_text())


def within(group, name, value):
    """False outside the limits, and also for a value that is not a number."""
    low, high = LIMITS[group][name]
    return math.isfinite(value) and low <= value <= high
