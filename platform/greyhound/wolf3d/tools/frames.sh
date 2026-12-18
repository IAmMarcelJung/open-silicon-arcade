#!/bin/sh
# frames.sh DIR [MS]: fb hash at every frame_mark of a tools/variant.sh build (DIR = gen/v/NAME),
# keyed by demoptr (demo playback reads a fixed command per frame, tics = DEMOTICS) -> DIR/frames.txt.
# Compare two builds: tools/frames_cmp.py DIR_A DIR_B.
set -e
d=$1; ms=${2:-${FRAMES_MS:-200000}}
sym() { echo 0x$(riscv-none-elf-nm $d/wolf3d.elf | awk -v s=$1 '$3 == s {print $1}'); }
../sdk/tools/rvsim/rvsim -b 4194304 -q -t $ms -m $(sym frame_mark) -K $(sym demoptr) -H $d/frames.txt -M /dev/null \
    $d/wolf3d-full.bin > /dev/null 2> $d/frames_log.txt || true
wc -l < $d/frames.txt
