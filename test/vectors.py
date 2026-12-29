# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""The official Ascon vectors through pd_ascon. All 1,089 of
AEAD128 in both directions, and XOF128 for messages of up to 32 bytes. Also the
other tests of the block, of which test_blocks.py runs only a part."""
import pytest

from test_blocks import BLOCKS, HERE, PERM, build, simulator

BLOCKS["paddock/ascon:latch"] = ("ascon_slot", [HERE / "paddock/ascon_slot.v", "paddock/pd_ascon.v", *PERM,
                                                "common/latch.v"])
SHARES = 32
ALL = [test.split(".")[1] for test in simulator.tests("cocotb_ascon")]


@pytest.mark.parametrize("share", range(SHARES))
@pytest.mark.parametrize("test", [test for test in ALL if "official" in test])
def test_vectors(test, share, tmp_path):
    simulator.run(build("paddock/ascon:latch"), f"cocotb_ascon.{test}", tmp_path, {"SHARE": f"{share}/{SHARES}"})


@pytest.mark.parametrize("test", [test for test in ALL if "official" not in test])
def test_the_rest(test, tmp_path):
    simulator.run(build("paddock/ascon:latch"), f"cocotb_ascon.{test}", tmp_path)
