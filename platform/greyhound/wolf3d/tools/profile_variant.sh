#!/bin/sh
# profile_variant.sh DIR: rvsim profile of a tools/variant.sh build (DIR = gen/v/NAME) over the demo
# frames FIRST..LAST of its marks.txt (+ its w_screen.txt what-if if present) -> DIR/profile.{txt,json}.
set -e
d=$1; first=${FIRST:-150}; last=${LAST:-500}
win=$(python3 -c "
m=[int(l.split()[0]) for l in open('$d/marks.txt')]
print(m[$first]*1000//${F_CPU:-25175000}, m[$last]*1000//${F_CPU:-25175000}+1)")
set -- $win
opts=""; [ -f $d/w_screen.txt ] && opts="-W $d/w_screen.txt"
../sdk/tools/rvsim/rvsim -b 4194304 $opts ${RVSIM_OPTS:-} -q -t $2 -S $1 -P $d/prof_raw.txt $d/wolf3d-full.bin >/dev/null 2>&1 || true
python3 ../sdk/tools/rvsim/profile.py $d/prof_raw.txt $d/wolf3d.elf --nm riscv-none-elf-nm --top 40 \
    --json $d/profile.json > $d/profile.txt
