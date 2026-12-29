# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""cal_ctrl against its Python reference, clock by clock."""
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly

from model.cal_ctrl import ASK, IDLE, OPENING, SEARCH, CalCtrl, Inputs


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
    x = Inputs(enable=[1] * n, manual=[0] * n, is_open=[0] * n, health_fail=[0] * n,
               spread_fail=[0] * n, tune_fail=[0] * n)
    for name in ("auto_cal", "lock", "inhibit", "manual", "open", "health_fail", "spread_fail",
                 "tune_fail", "s_valid", "m_ready", "s_verdict_valid"):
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
            if x.is_open[r] and rng.random() < 0.01:
                x.is_open[r] = 0
                rng.choice([x.health_fail, x.spread_fail])[r] = 1
        x.request = tuple(r for r in range(n) if rng.random() < 0.5) if rng.random() < 0.02 else ()
        x.full = rng.getrandbits(1)
        x.taken = rng.random() < 0.5
        x.verdict = int(rng.random() < 0.6) if model.state == SEARCH and rng.random() < 0.2 else None
        if model.state == OPENING and rng.random() < 0.1:
            rng.choice([x.is_open, x.is_open, x.health_fail])[model.racer] = 1

        for name in ("auto_cal", "lock", "inhibit"):
            getattr(dut, name).value = getattr(x, name)
        for name, port in (("enable", "enable"), ("manual", "manual"), ("is_open", "open"),
                           ("health_fail", "health_fail"), ("spread_fail", "spread_fail"),
                           ("tune_fail", "tune_fail")):
            getattr(dut, port).value = bits(getattr(x, name))
        dut.s_racers.value = sum(1 << r for r in x.request)
        dut.s_full.value, dut.s_valid.value = x.full, bool(x.request)
        dut.m_ready.value = x.taken
        dut.s_verdict_valid.value, dut.s_verdict_pass.value = x.verdict is not None, x.verdict or 0
        await ReadOnly()
        out = model.step(x)
        attempts = max(attempts, *model.attempts)
        assert dut.busy.value == (out.state != IDLE) and dut.cancel.value == out.abort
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
                x.health_fail[r] = x.spread_fail[r] = x.tune_fail[r] = 0
            elif out.accept[r] == 0:
                x.tune_fail[r] = 1
            if out.close[r]:
                x.is_open[r] = 0
    assert len(seen) >= 20 and attempts == 3
