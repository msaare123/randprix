#!/bin/sh
# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
# Builds the chip as the Tiny Tapeout action does, in a few minutes. Needs
# Docker. Result: runs/chip/final, and test/gate_level_netlist.v for the
# gate-level test. Not included: the precheck.
set -eu

IMAGE=ghcr.io/librelane/librelane:3.1.0
PDK_ROOT=${PDK_ROOT:-$HOME/.cache/randprix-pdk}
TOOLS=https://raw.githubusercontent.com/TinyTapeout/tt-support-tools/18d837117bb87eb958fb0bd8702b498aed1652f7

cd "$(dirname "$0")/.."
command -v docker >/dev/null || PATH=$PATH:/Applications/Docker.app/Contents/Resources/bin
rm -rf runs/chip
mkdir -p "$PDK_ROOT" runs/chip
[ -f runs/tt_block_2x2_pgvdd.def ] || curl -fsSL -o runs/tt_block_2x2_pgvdd.def \
    "$TOOLS/tech/ihp-sg13cmos5l/def/tt_block_2x2_pgvdd.def"

python3 scripts/config.py

# The settings that tt_tool.py adds to src/config.json for a 2x2 design
python3 - <<'PY'
import json, re
sources = re.findall(r'^    - "(.*\.v)"', open("info.yaml").read(), re.M)
config = json.load(open("src/config.json"))
config.update({
    "DESIGN_NAME": "tt_um_msaare123_randprix", "VERILOG_FILES": [f"dir::{s}" for s in sources],
    "DIE_AREA": "0 0 419.52 313.74", "FP_DEF_TEMPLATE": "dir::../runs/tt_block_2x2_pgvdd.def",
    "VDD_PIN": "VPWR", "GND_PIN": "VGND", "RT_MAX_LAYER": "Metal4"})
json.dump(config, open("src/config_merged.json", "w"), indent=2)
PY

# LibreLane loads the plugin from the folder it runs in
docker run --rm -v "$PWD:/work" -v "$PDK_ROOT:/pdk" -w /work \
    -e HOME=/tmp -e PDK_ROOT=/pdk -e PYTHONDONTWRITEBYTECODE=1 "$IMAGE" \
    python3 -m librelane --pdk-root /pdk --pdk ihp-sg13cmos5l \
    --run-tag chip --force-run-dir /work/runs/chip --hide-progress-bar \
    src/config_merged.json >runs/chip.log 2>&1 </dev/null \
    || { grep -A8 ERROR runs/chip.log >&2; exit 1; }

cp runs/chip/final/nl/tt_um_msaare123_randprix.nl.v test/gate_level_netlist.v
grep -h "All shapes on net" runs/chip/*-openroad-irdropreport/*.log
grep -h "Circuits match" runs/chip/*-netgen-lvs/*.log
