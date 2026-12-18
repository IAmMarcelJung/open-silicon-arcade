#!/bin/sh
# variant.sh NAME SRAM_LD [W_SCREEN] [MAKE ARGS...]: build with SRAM_TEXT_LD=SRAM_LD, FRAME_MARK=1
# into gen/v/NAME, run rvsim EMU_MS (default 400000) with -M; W_SCREEN=1 adds the what-if
# "screen surfaces in fabric RAM at 3 cycles" (rvsim -W). Prints frame_stats over FIRST..LAST.
# RVSIM_OPTS = more rvsim options (SOUND=1: make -s -p SOUND=1 | grep SND_EMU_OPTS, + "-F DIR": samples -> DIR/audio.u8).
set -e
name=$1; ld=$2; wscreen=${3:-0}; shift 3 || shift $#
out=gen/v/$name
mkdir -p $out
make -s FRAME_MARK=1 SRAM_TEXT_LD="$ld" "$@" wolf3d-full.bin >/dev/null 2>&1 || { echo "$name: build failed" >&2; exit 1; }
cp wolf3d.elf wolf3d-full.bin $out/
opts=""
if [ "$wscreen" = 1 ]; then
    s=$(riscv-none-elf-nm $out/wolf3d.elf | awk '$3=="_ZL13screen_pixels"{print $1}')
    lo=$((0x$s)); echo "$lo $((lo + 2 * 320 * 200))" > $out/w_screen.txt
    opts="-W $out/w_screen.txt"
fi
../sdk/tools/rvsim/rvsim -b 4194304 $opts ${RVSIM_OPTS:-} -q -t ${EMU_MS:-400000} -M $out/marks.txt $out/wolf3d-full.bin \
    2> $out/rvsim.txt >/dev/null || true
echo "$name (screen what-if $wscreen): $(python3 tools/frame_stats.py $out/marks.txt ${FIRST:-150} ${LAST:-500}) | $(grep 'by cause' $out/rvsim.txt | sed 's/.*cause: //')"
