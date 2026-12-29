# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Every proof holds for the RTL in src/: make test formal."""
import pytest

from prove import PROOFS, prove


@pytest.mark.parametrize("proof", PROOFS)
def test_proven(proof):
    failure = prove(proof)
    assert failure is None, failure
