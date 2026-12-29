# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Makes src/config.json, the only settings file that Tiny Tapeout reads.

  python3 scripts/config.py            writes it
  python3 scripts/config.py --check    fails if it is out of date

  src/config_tt.json          the template of Tiny Tapeout, never edited
  src/config_randprix.json    our settings. They win where both have one
"""
import json
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
NOTE = "Made by scripts/config.py from config_tt.json and config_randprix.json. Edit config_randprix.json instead."


def merged():
    tt, ours = (json.loads((SRC / f"config_{name}.json").read_text()) for name in ("tt", "randprix"))
    return json.dumps({**tt, **ours, "//": NOTE}, indent=2) + "\n"


if __name__ == "__main__":
    target = SRC / "config.json"
    if sys.argv[1:] == ["--check"]:
        if target.read_text() != merged():
            sys.exit("src/config.json is out of date: run python3 scripts/config.py")
        print("config: src/config.json is up to date")
    else:
        target.write_text(merged())
