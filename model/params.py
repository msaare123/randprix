# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Loads params.toml, the one place for ring values and limits."""
import tomllib
from pathlib import Path

PARAMS = tomllib.loads((Path(__file__).parent / "params.toml").read_text())
