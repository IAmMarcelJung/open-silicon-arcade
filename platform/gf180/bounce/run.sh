#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# run.sh [single] [DIV [FRAMES]] | sweep | fine MHZ... | loops [DIV [FRAMES]]: st7735_bounce SPI check (README.md) at
# 125 MHz / DIV (default 25 = 5.0 MHz, the upstream clock), the 125 MHz / 25..10 sweep, fine clocks (Pico sys clock
# changed, restored after), or the A/B bitstream without the loop fix. single: one CRC over init + all frames (no DMA
# chain; fallback if the chain self-test fails). Files streamed over USB.
# MPREMOTE = mpremote command (default: mpremote; add "connect PORT resume").
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
PKG=$(echo "$HERE"/../../../bitstreams/gf180/bounce-*)
DIR=$(mktemp -d); trap 'rm -rf "$DIR"' EXIT
cp "$HERE"/../pico/gf180_board.py "$HERE"/pico/bounce.py "$HERE"/pico/bounce_crc.py "$PKG"/bounce.bit \
   "$PKG"/bounce_loops.bit "$DIR"
SINGLE=False
if [ "${1:-}" = single ]; then SINGLE=True; shift; fi
case "${1:-}" in
sweep) CALL="bounce.sweep(single=$SINGLE)" ;;
fine) shift; CALL="bounce.fine(($(printf '%s,' "$@")), single=$SINGLE)" ;;
loops) CALL="bounce.run(div=${2:-bounce.DIV_UPSTREAM}, frames=${3:-bounce.FRAMES}, bitstream='bounce_loops.bit', single=$SINGLE)" ;;
*) CALL="bounce.run(div=${1:-bounce.DIV_UPSTREAM}, frames=${2:-bounce.FRAMES}, single=$SINGLE)" ;;
esac
${MPREMOTE:-mpremote} mount "$DIR" exec "import bounce; $CALL"
