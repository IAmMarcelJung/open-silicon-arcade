#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# run.sh [LOADS]: oscillation test (README.md): osc_quiet.bit then osc.bit, LOADS loads each; files streamed over USB.
# MPREMOTE = mpremote command (default: mpremote; add "connect PORT resume" as needed).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
PKG=$(echo "$HERE"/../../../bitstreams/gf180/osc-*)
DIR=$(mktemp -d); trap 'rm -rf "$DIR"' EXIT
mkdir "$DIR/bitstreams"
cp "$HERE"/../pico/gf180_board.py "$HERE"/pico/osc_run.py "$HERE"/pico/osc_decode.py "$DIR"
cp "$PKG"/osc.bit "$PKG"/osc_quiet.bit "$DIR/bitstreams"
# drop cached modules: with "resume" (no soft reset) an old osc_run would run
${MPREMOTE:-mpremote} mount "$DIR" exec "import sys
for m in ('osc_run', 'osc_decode', 'gf180_board'):
    sys.modules.pop(m, None)
import osc_run; osc_run.run(loads=${1:-osc_run.LOADS})"
