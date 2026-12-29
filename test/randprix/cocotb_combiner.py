# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""combiner against its Python reference, for every possible input."""
from itertools import product

import cocotb
from cocotb.triggers import Timer

from model.combiner import combiner


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def same_as_the_model(dut):
    n, min_usable = len(dut.s_axis_tready), int(dut.MIN_USABLE.value)
    outputs = 0
    for bits in product((0, 1), repeat=3 * n):
        is_open, tvalid, tdata = bits[:n], bits[n:2 * n], bits[2 * n:]
        for port, value in ((dut.open, is_open), (dut.s_axis_tvalid, tvalid), (dut.s_axis_tdata, tdata)):
            port.value = sum(b << i for i, b in enumerate(value))
        await Timer(1, "ns")
        ready, valid, data = combiner(is_open, tvalid, tdata, min_usable)
        assert int(dut.s_axis_tready.value) == sum(b << i for i, b in enumerate(ready)), bits
        assert dut.m_axis_tvalid.value == valid and dut.m_axis_tdata.value == data, bits
        outputs += valid
    assert outputs
