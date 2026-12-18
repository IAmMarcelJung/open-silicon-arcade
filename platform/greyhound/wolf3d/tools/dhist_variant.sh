#!/bin/sh
# dhist_variant.sh DIR [TOP]: PSRAM data-access histogram (rvsim -D) of a tools/variant.sh build over the
# demo frames FIRST..LAST of its marks.txt -> DIR/dhist.txt + DIR/dhist_top.txt (objects + functions).
set -e
d=$1; first=${FIRST:-150}; last=${LAST:-500}
win=$(python3 -c "
m=[int(l.split()[0]) for l in open('$d/marks.txt')]
print(m[$first]*1000//${F_CPU:-25175000}, m[$last]*1000//${F_CPU:-25175000}+1)")
set -- $win
../sdk/tools/rvsim/rvsim -b 4194304 -q -t $2 -S $1 -D $d/dhist.txt $d/wolf3d-full.bin >/dev/null 2>&1 || true
python3 ../sdk/tools/rvsim/dhist.py $d/dhist.txt $d/wolf3d.elf --nm riscv-none-elf-nm --top ${TOP:-20} > $d/dhist_top.txt
