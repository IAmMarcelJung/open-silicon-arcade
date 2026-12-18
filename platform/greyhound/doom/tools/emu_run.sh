#!/bin/bash
# emu_run.sh OUT_DIR EMU_MS HDR_DIR make-vars...: build with the make vars, run `make emu` (rvsim, EMU_MS ms), keep
# doom-full.bin, doom.elf, the console and the rvsim stats in OUT_DIR (large, outside git). HDR_DIR = icache_fb header dir.
set -e
out=$1 ms=$2 hdr=$3; shift 3
mkdir -p "$out"
make "$@" EXTRA_CFLAGS=-I"$hdr" doom-full.bin > "$out/build.log" 2>&1
cp doom.elf doom-full.bin "$out"/
make emu "$@" EXTRA_CFLAGS=-I"$hdr" EMU_MS="$ms" > "$out/emu.log" 2>&1
cp emu/console.txt "$out"/
grep -E "marker|stack|stop|fabric icache|cycles by cause" "$out/emu.log" || true
