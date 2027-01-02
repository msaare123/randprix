# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""The handshake rule, checked on a running simulation.

An offer stays as it is until it is taken. It may be withdrawn only when the
receiver allows it, for example when a gate closes.
"""
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge


async def holds(clk, valid, ready, *fields, withdrawn=lambda: False):
    """Runs for ever. start_soon it for every stream; a broken rule fails the test."""
    while True:
        if not valid.value:
            await RisingEdge(valid)
            await FallingEdge(clk)
        while valid.value:
            await ReadOnly()        # A test may change an input at this edge too
            offer = [f.value for f in fields]
            if ready.value:
                await FallingEdge(clk)
                continue
            allowed = withdrawn()
            await FallingEdge(clk)
            if allowed or withdrawn():
                continue
            assert valid.value, f"{valid._path} withdrawn"
            assert [f.value for f in fields] == offer, f"data of {valid._path} changed"
