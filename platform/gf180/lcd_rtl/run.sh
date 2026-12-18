#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# run.sh [DIV [FRAMES]] | run.sh sweep: LCD RTL test (README.md) at 125 MHz / DIV (default 22 = 5.68 MHz, Doom's
# first planned clock), or the clock sweep; files streamed over USB. MPREMOTE = mpremote command (default: mpremote;
# add "connect PORT resume").
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
BIT=$(echo "$HERE"/../../../bitstreams/gf180/lcd_rtl-*/lcd_rtl.bit)
DIR=$(mktemp -d); trap 'rm -rf "$DIR"' EXIT
cp "$HERE"/../pico/gf180_board.py "$HERE"/pico/lcd_rtl.py "$HERE"/pico/lcd_rtl_crc.py "$BIT" "$DIR"
if [ "${1:-}" = sweep ]; then
    CALL="lcd_rtl.sweep()"
else
    CALL="lcd_rtl.run(div=${1:-lcd_rtl.DIV_DOOM}, frames=${2:-lcd_rtl.FRAMES})"
fi
${MPREMOTE:-mpremote} mount "$DIR" exec "import lcd_rtl; $CALL"
