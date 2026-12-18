#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# ref_combos.sh: byte-identity gate of the multi-game flash images (Makefile combo / combo-menu); exit 1 on any
# mismatch. Needs the shareware Doom WAD (tools/fetch_wad.sh) and *.WL1 in WL1_DIR, as ../doom|wolf3d ref_images.sh.
#   platform/greyhound/tools/ref_combos.sh [make args...]
cd "$(dirname "$0")/.."
. ../../common/tools/ref_images.sh
REF_LOG=/tmp/ref_combos
ref_clean() { for d in doom wolf3d boot_select; do make -s -C $d clean > /dev/null 2>&1; done; }
img() { local n=$1 ref=$2; shift 2; ref_img $n $ref boot_select/combo.bin "$@"; }   # name sha256[:8] make args...
img combo        62425db5 combo "$@"
img combo-menu   a4429f4b combo-menu "$@"
img combo-menu8m daa3567e combo-menu COMBO_FLASH=8388608 "$@"
ref_clean
ref_end "all combo images byte-identical" "COMBO MISMATCH"
