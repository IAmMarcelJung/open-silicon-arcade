#!/bin/bash
# ref_images.sh: the Greyhound Wolf3D byte-identity gate. Builds every board image (needs the shareware *.WL1 in
# WL1_DIR) and compares its sha256 with the reference; exit 1 on any mismatch.
#   platform/greyhound/wolf3d/tools/ref_images.sh [make args...]
cd "$(dirname "$0")/.."
. ../../../common/tools/ref_images.sh
REF_LOG=/tmp/wolf_ref
ref_clean() { make -s clean > /dev/null 2>&1; }
img() { local n=$1 ref=$2; shift 2; ref_img $n $ref wolf3d-full.bin board "$@"; }   # name sha256[:8] make args...
img v3        11b1e0e3 BOARD_WIRING=v3 "$@"
img v4-d1pal  cf773ba6 BOARD_WIRING=v4-d1pal "$@"
img v4-p8di4f d506383d BOARD_WIRING=v4-p8di4f "$@"
img v4-p4dp   c332bec1 BOARD_WIRING=v4-p4dp "$@"
img v4-p8dpn  e7731424 BOARD_WIRING=v4-p8dpn "$@"
img v4h-d1    36224c1e BOARD_WIRING=v4h-d1 "$@"
img v4h-t5    bc4cd11f BOARD_WIRING=v4h-t5 "$@"
img combo-v3  9018654c BOARD_WIRING=v3 IMAGE_BASE=0x010000 FLASH_SIZE=8388608 "$@"
img combo-p8di4f 157d4a54 BOARD_WIRING=v4-p8di4f IMAGE_BASE=0x010000 FLASH_SIZE=8388608 "$@"
ref_end "all reference images byte-identical" "REFERENCE MISMATCH"
