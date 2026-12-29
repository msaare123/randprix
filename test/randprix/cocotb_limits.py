# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""limits against its Python reference, at every limit and at random."""
import random

import cocotb
from cocotb.triggers import Timer

from model.limits import LIMITS, accepted, past
from model.stats import Result


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def same_as_the_model(dut):
    rng, seen = random.Random(1), set()
    edges = {key: sorted({v for limit in LIMITS.values() for k, value in limit.items() if k.startswith(key)
                          for v in (value if isinstance(value, list) else [value])})
             for key in ("acc", "sum", "tmo")}
    top = {"acc": (1 << 15) - 1, "sum": (1 << 20) - 1, "tmo": 31}
    good = {"acc": 20_000, "sum": 540_000, "tmo": 0}
    cases = [{**good, key: v + d} for key in edges for v in edges[key] for d in (-1, 0, 1)]
    cases += [{key: rng.choice([0, top[key], good[key], rng.randint(0, top[key]),
                                rng.choice(edges[key]) + rng.randint(-1, 1)]) for key in top}
              for _ in range(3000)]
    for case in cases:
        for level in range(4):
            dut.min_laps.value = level
            for key, value in case.items():
                getattr(dut, key).value = value
            await Timer(1, "ns")
            result = Result(case["acc"], case["sum"], 0, case["tmo"], 256)
            want = accepted(result, level), past(result, "warning", level), past(result, "fail", level)
            assert (dut.accept.value, dut.warning.value, dut.fail.value) == want, (case, level)
            seen.add(want)
    assert len(seen) == 4       # Accepted, neither, warning, fail
