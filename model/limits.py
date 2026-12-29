# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""The accept, warning and fail limits, applied to one stats result.

min_laps is the MINLAPS register, 0 to 3. A higher level demands longer races,
for a chip with less thermal noise than expected. No level is weaker than 0.
"""
from model.params import PARAMS

LIMITS = PARAMS["limits"]


def accepted(result, min_laps=0):
    """True if a calibration may end with this result."""
    limit = LIMITS["accept"]
    return (result.acc >= limit["acc_min"]
            and limit["sum_min"][min_laps] <= result.sum <= limit["sum_max"][min_laps]
            and result.tmo <= limit["tmo_max"])


def past(result, name, min_laps=0):
    """True if a result is past the "warning" or "fail" limit."""
    limit = LIMITS[name]
    return (result.acc < limit["acc_min"] or result.sum < limit["sum_min"][min_laps]
            or result.tmo > limit["tmo_max"])
