# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""cal_ctrl against its Python reference, clock by clock."""
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly

from model.cal_ctrl import ASK, IDLE, SEARCH, CalCtrl, Inputs
from model.health_gate import CLOSED, FAILED, OPEN, TESTING

GATE = [CLOSED, TESTING, OPEN, FAILED]      # Their numbers in the RTL


def bits(values):
    return sum(bool(v) << i for i, v in enumerate(values))


@cocotb.test(timeout_time=20, timeout_unit="ms")
@cocotb.parametrize(seed=[1, 2, 3])
async def same_as_the_model(dut, seed):
    """Random settings, requests, pauses and answers of the tuner and the gates."""
    n, rng = len(dut.open), random.Random(seed)
    model, seen, attempts = CalCtrl(n), set(), 0
    dut.rst_n.value = 0
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    x = Inputs(enable=[1] * n, manual=[0] * n, gate=[CLOSED] * n)
    for name in ("auto_cal", "lock", "inhibit", "manual", "gate_state", "s_valid", "m_ready", "s_verdict_valid"):
        getattr(dut, name).value = 0
    dut.enable.value = (1 << n) - 1
    for _ in range(3):
        await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    for _ in range(40_000):
        # A chip lives through long quiet times, and pauses of any length
        if rng.random() < 0.004:
            x.auto_cal ^= 1
        if rng.random() < (0.2 if x.inhibit else 0.01):
            x.inhibit ^= 1
        if rng.random() < 0.002:
            x.lock ^= 1                     # The chip never clears it
        for r in range(n):
            if rng.random() < (0.02 if x.enable[r] else 0.1):
                x.enable[r] ^= 1
            if rng.random() < (0.1 if x.manual[r] else 0.01):
                x.manual[r] ^= 1
            if x.gate[r] == OPEN and rng.random() < 0.01:
                x.gate[r] = FAILED
            elif x.gate[r] == TESTING and rng.random() < 0.02:
                x.gate[r] = rng.choice([OPEN, OPEN, FAILED])
        x.request = tuple(r for r in range(n) if rng.random() < 0.5) if rng.random() < 0.02 else ()
        x.full = rng.getrandbits(1)
        x.taken = rng.random() < 0.5
        x.verdict = int(rng.random() < 0.6) if model.state == SEARCH and rng.random() < 0.2 else None

        for name in ("auto_cal", "lock", "inhibit"):
            getattr(dut, name).value = getattr(x, name)
        for name in ("enable", "manual"):
            getattr(dut, name).value = bits(getattr(x, name))
        dut.gate_state.value = sum(GATE.index(g) << 2 * r for r, g in enumerate(x.gate))
        dut.s_racers.value = sum(1 << r for r in x.request)
        dut.s_full.value, dut.s_valid.value = x.full, bool(x.request)
        dut.m_ready.value = x.taken
        dut.s_verdict_valid.value, dut.s_verdict_pass.value = x.verdict is not None, x.verdict or 0
        await ReadOnly()
        out = model.step(x)
        attempts = max(attempts, *model.attempts)
        assert dut.busy.value == out.run and dut.cancel.value == out.abort
        assert dut.close.value == bits(out.close) and dut.cal_busy.value == bits(out.busy)
        assert dut.m_valid.value == (out.state == ASK and not out.abort)
        if out.state != IDLE:
            assert int(dut.racer.value) == out.racer and dut.m_full.value == out.full
        verdicts = [a for a in out.accept if a is not None]
        assert dut.m_verdict_valid.value == bool(verdicts)
        if verdicts:
            assert dut.m_verdict_pass.value == verdicts[0]
        seen.add((out.state, model.auto, out.full, out.abort))
        await FallingEdge(dut.clk)
        for r in range(n):
            if out.accept[r]:
                x.gate[r] = TESTING
            elif out.accept[r] == 0:
                x.gate[r] = CLOSED
            if out.close[r] and x.gate[r] != FAILED:
                x.gate[r] = CLOSED
    assert len(seen) >= 20 and attempts == 3
