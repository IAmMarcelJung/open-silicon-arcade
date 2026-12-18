#!/bin/bash
# ref_images.sh: the Greyhound Doom byte-identity gate. Builds every reference image (needs doom1.wad,
# tools/fetch_wad.sh) and compares its sha256 with the reference; exit 1 on any mismatch. References since the
# QUIT_RESTART=1 / SAVELOAD=0 defaults (frames unchanged, frames_gate.sh; QUIT_RESTART=0 SAVELOAD=1 = the engine
# 224151d references).
#   platform/greyhound/doom/tools/ref_images.sh [make args...]
cd "$(dirname "$0")/.."
FR="CODE_STORE=fabric CODE_LOAD=copy FRAME_MARK=1 SOUND=1 AUDIO_NXT=1 AUDIO_OUT=i2s IRQ_VEC=sram SND_LAYOUT=c FB_RENDER=1
    FB_READS=0 PSRAM_FREAD=1 WAD_FAB=8 FB_CFG_RETRY=1 FB_CFG_HOLD_MS=0"
. ../../../common/tools/ref_images.sh
REF_LOG=/tmp/ref_images
ref_clean() { make -s clean > /dev/null 2>&1; }
img() { local n=$1 ref=$2; shift 2; ref_img $n $ref doom-full.bin "$@"; }   # name sha256[:8] make args...
img default       0c59bd28 doom-full.bin "$@"
img fbr-flash     bc8e0463 doom-full.bin FB_RENDER=1 "$@"
img board-default 08658b77 board-default "$@"
img p8di4f        a49816f2 doom-full.bin $FR FABRIC_DESIGN=p8di4f "$@"
img p4dp          19544746 doom-full.bin $FR FABRIC_DESIGN=p4dp "$@"
img p8dpn         25c32b3c doom-full.bin $FR FABRIC_DESIGN=p8dpn "$@"
img d1-pal        107f3230 d1-image D1_PAL=pal_en "$@"
img d1-rgb332     d0fbe5d5 d1-image D1_PAL=none "$@"
img fb444h-d1     75c89c05 fb444h-image "$@"
img fb444h-t5     5fe83ac3 fb444h-image FB444H_TOP=fb444h_t5 "$@"
img combo-doom    2c4542f5 board-default IMAGE_BASE=0x400000 FLASH_SIZE=8388608 "$@"
make -s clean > /dev/null 2>&1
ref_end "all reference images byte-identical" "REFERENCE MISMATCH"
