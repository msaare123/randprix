#!/bin/sh
# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
# Lays out the racer macro with LibreLane in Docker, in the version that the
# Tiny Tapeout action uses, and checks the netlist after layout.
#
#   result   runs/racer/final in the repository (git-ignored)
#   PDK      downloaded once to PDK_ROOT, by default ~/.cache/randprix-pdk
set -eu

IMAGE=ghcr.io/librelane/librelane:3.1.0
PDK_ROOT=${PDK_ROOT:-$HOME/.cache/randprix-pdk}

cd "$(dirname "$0")/../.."
command -v docker >/dev/null || PATH=$PATH:/Applications/Docker.app/Contents/Resources/bin
rm -rf runs/racer
mkdir -p "$PDK_ROOT" runs/racer
docker run --rm -v "$PWD:/work" -v "$PDK_ROOT:/pdk" -w /work \
    -e HOME=/tmp -e PDK_ROOT=/pdk "$IMAGE" \
    python3 -m librelane --pdk-root /pdk --pdk ihp-sg13cmos5l \
    --run-tag racer --force-run-dir runs/racer --hide-progress-bar \
    macro/racer/config.json >runs/racer.log 2>&1 \
    || { grep -A5 ERROR runs/racer.log >&2; exit 1; }

python -m spice.racer_netlist runs/racer/final/nl/racer.nl.v
