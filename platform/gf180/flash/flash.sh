#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# flash.sh IMAGE: write IMAGE to the QSPI Pmod flash on the gf180 board, streamed over USB (the Pico flash is too small).
# flash.sh --id: only the chip IDs (PASS / FAIL per chip), nothing written.
# The Pmod: qspi_flash_psram_pmod, 74AHC138 not fitted, CS bridged (flash + one PSRAM, both IDs checked).
# MPREMOTE = mpremote command (default: mpremote; add "connect PORT resume" as needed).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
PKGS=$HERE/../../../bitstreams/gf180
PKG=flash_loader_dec
LOADER=("$PKGS/$PKG"-*/"$PKG.bit")
[ ${#LOADER[@]} -eq 1 ] && [ -f "${LOADER[0]}" ] || { echo "want one $PKG-*/$PKG.bit in $PKGS" >&2; exit 1; }
DIR=$(mktemp -d); trap 'rm -rf "$DIR"' EXIT
cp "$HERE"/../pico/{gf180_board,flash_pmod}.py "$DIR"
cp "${LOADER[0]}" "$DIR/flash_loader.bit"
if [ "${1:?IMAGE or --id}" = --id ]; then
    CALL="flash_pmod.check()"
else
    ln "$(realpath "$1")" "$DIR/image.bin" 2>/dev/null || cp "$1" "$DIR/image.bin"
    CALL="flash_pmod.run('image.bin')"
fi
${MPREMOTE:-mpremote} mount "$DIR" exec "import flash_pmod; $CALL"
