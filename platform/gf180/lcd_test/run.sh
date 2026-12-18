#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# run.sh [BAUD]: load the LCD pass-through bitstream and draw the test picture (README.md); files streamed over USB.
# MPREMOTE = mpremote command (default: mpremote; add "connect PORT resume" as needed).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
BIT=$(echo "$HERE"/../../../bitstreams/gf180/lcd_test-*/lcd_test.bit)
DIR=$(mktemp -d); trap 'rm -rf "$DIR"' EXIT
cp "$HERE"/../pico/gf180_board.py "$HERE"/pico/lcd_test.py "$BIT" "$DIR"
${MPREMOTE:-mpremote} mount "$DIR" exec "import lcd_test; lcd_test.run(baud=${1:-lcd_test.BAUD})"
