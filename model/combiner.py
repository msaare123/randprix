# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Bit-exact reference for the RTL block `gp_combiner`: XOR of all open channels.

Purely combinational: the outputs follow the inputs in the same clock. Its
output is always taken, because the shift register never makes it wait.
RAW and LAP go around the combiner.

  combiner  one clock of the block
  alarm     too few enabled racers are healthy
"""
from functools import reduce
from operator import xor

from model.params import PARAMS


def combiner(is_open, tvalid, tdata, min_usable=PARAMS["output"]["min_usable"]):
    """One clock, with one list element per racer. Returns (tready list, tvalid, tdata)."""
    usable = sum(is_open) >= min_usable
    all_here = all(v for o, v in zip(is_open, tvalid) if o)
    out_valid = usable and any(is_open) and all_here
    out_data = reduce(xor, (d for o, d in zip(is_open, tdata) if o), 0) if out_valid else 0
    # A closed channel, or any channel while too few are open, is emptied and dropped
    tready = [not (o and usable) or out_valid for o in is_open]
    return tready, out_valid, out_data


def alarm(healthy, enable, min_usable=PARAMS["output"]["min_usable"]):
    """One list element per racer. A racer in calibration is still healthy, see health_gate."""
    return sum(h and e for h, e in zip(healthy, enable)) < min_usable
