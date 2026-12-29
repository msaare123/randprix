# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""trim_dec against its Python reference, for every code."""
import random

import cocotb
from cocotb.triggers import Timer

from model.trim_dec import trim_dec


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def every_code(dut):
    rng = random.Random(1)
    for coarse in range(-8, 8):
        for step in range(-8, 8):
            for choice in (0, 0xFFFF, 0x5555, 0x00FF, rng.getrandbits(16), 1 << rng.randrange(16)):
                dut.trim_coarse.value = coarse
                dut.trim_medium.value = step
                dut.trim_choice.value = choice
                await Timer(1, "ns")
                assert dut.sel.value == trim_dec(coarse, step, choice), (coarse, step, choice)
