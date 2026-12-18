#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# ref_images.sh: the DI-OWAS byte-identity gate. Builds Doom, Wolf3D and the game-menu flash image with the README
# commands ("Building (DI-OWAS)") and compares each sha256 with the reference (docs/BUILD.md section 8); exit 1 on
# any mismatch. Needs NEORV32_HOME at 90a4c867 (writable: the builds compile image_gen there), doom/doom1.wad
# (tools/fetch_wad.sh) and the shareware *.WL1 in WL1_DIR.
#   platform/di-owas/tools/ref_images.sh [make args...]
cd "$(dirname "$0")/.."
. ../../common/tools/ref_images.sh
REF_LOG=/tmp/di_owas_ref
clean() { for d in doom wolf3d gamemenu; do make -s -C $d clean > /dev/null 2>&1; done; }
GAMES="DOOM=../doom/build/doom.bin WOLF3D=../wolf3d/build/wolf3d.bin"
clean
ref_img doom       87f5b4a1 doom/build/doom.bin -C doom DOOM_OPT=1 DOOM_VGA=1 "$@"
ref_sha doom_exe   bbefd5b6 doom/build/doom_exe.bin
ref_img wolf3d     51771b56 wolf3d/build/wolf3d.bin -C wolf3d WOLF_OPT=1 "$@"
ref_sha wolf3d_exe fac7c634 wolf3d/build/wolf3d_exe.bin
ref_img flash      0c989776 gamemenu/build/flash.img -C gamemenu flash LOGO=di-owas GAMES="$GAMES" "$@"
clean
ref_end "all reference images byte-identical" "REFERENCE MISMATCH"
