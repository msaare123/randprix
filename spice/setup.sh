#!/bin/sh
# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
# Fetches the SPICE tools at fixed versions into spice/.tools (git-ignored) and
# compiles the transistor model. ngspice itself comes from the system:
# brew install ngspice, or the container in CI. Usage: spice/setup.sh
set -eu

PDK_COMMIT=e73adb4045731ddec21634146d536380057f6a26
VAF_VERSION=v24.0.2mob
case "$(uname -s)-$(uname -m)" in
    Darwin-arm64) VAF_FILE=openvaf-r-$VAF_VERSION-macos-aarch64.tar.gz
                  VAF_SHA=022d5659257239af98f5e8ee59e2fe4403e1b2e694a06461152d5251c0ad0196 ;;
    Linux-x86_64) VAF_FILE=openvaf-r-$VAF_VERSION-linux-x86_64.tar.gz
                  VAF_SHA=b12b7b1726d103e18c2588c3a1f91f8475cf03df8a3bde14d919797d221e3110 ;;
    *) echo "no OpenVAF build for this machine" >&2; exit 1 ;;
esac

cd "$(dirname "$0")"
mkdir -p .tools
cd .tools

command -v ngspice >/dev/null || { echo "ngspice is missing" >&2; exit 1; }

# Only the parts of the PDK that the simulations read
if [ "$(git -C pdk rev-parse HEAD 2>/dev/null)" != "$PDK_COMMIT" ]; then
    [ -d pdk/.git ] || git init -q pdk
    git -C pdk config remote.origin.url https://github.com/IHP-GmbH/IHP-Open-PDK
    git -C pdk config remote.origin.promisor true
    git -C pdk config remote.origin.partialclonefilter blob:none
    git -C pdk sparse-checkout set --no-cone \
        /ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/spice/ \
        /ihp-sg13cmos5l/libs.tech/ngspice/ /ihp-sg13cmos5l/libs.tech/verilog-a/ \
        /ihp-sg13g2/libs.tech/ngspice/models/ /ihp-sg13g2/libs.tech/verilog-a/
    git -C pdk fetch -q --depth 1 --filter=blob:none origin "$PDK_COMMIT"
    git -C pdk checkout -q "$PDK_COMMIT"
fi

if [ ! -f "$VAF_FILE" ]; then
    curl -fsSL -o vaf.part \
        "https://github.com/OpenVAF/OpenVAF-Reloaded/releases/download/$VAF_VERSION/$VAF_FILE"
    echo "$VAF_SHA  vaf.part" | shasum -a 256 -c - >/dev/null
    rm -rf openvaf && mkdir openvaf
    tar xzf vaf.part -C openvaf
    # The release edits the library paths after signing, so macOS refuses to load
    # them. The archive has passed its checksum above; sign the libraries again.
    if [ "$(uname -s)" = Darwin ]; then
        find openvaf -name '*.dylib' -exec codesign --force --sign - {} \; 2>/dev/null
    fi
    mv vaf.part "$VAF_FILE"
    rm -f psp103.osdi
fi

if [ ! -f psp103.osdi ]; then
    vaf=$(find "$PWD/openvaf" -type f -name 'openvaf*' -perm -u+x | head -1)
    "$vaf" -o "$PWD/psp103.osdi" pdk/ihp-sg13g2/libs.tech/verilog-a/psp103/psp103.va
fi
echo "SPICE tools ready"
