#!/bin/bash
# Frame-hash check of two Doom builds under rvsim -xm (singletics: frame n = same game state).
# Usage: [RVSIM_OPTS=-xc] hashcmp.sh <ref dir> <new dir> [emulated ms]; compares the frames both runs reached, in order.
set -e
R=$(cd "$(dirname "$0")" && pwd)/rvsim
MS=${3:-400000}
T=$(mktemp -d)
for d in "$1" "$2"; do
  e=$d/doom.elf
  K=0x$(riscv-none-elf-nm $e | awk '$3=="gametic"{print $1}')
  M=0x$(riscv-none-elf-nm $e | awk '$3=="I_FinishUpdate"{print $1}')
  $R -xm $RVSIM_OPTS -q -t $MS -m $M -K $K -H $T/$(basename $d).h $d/doom-full.bin 2>/dev/null || true
done
a=$T/$(basename $1).h; b=$T/$(basename $2).h
n=$(( $(wc -l < $a) < $(wc -l < $b) ? $(wc -l < $a) : $(wc -l < $b) ))
paste -d" " <(head -$n $a | cut -d" " -f1,2) <(head -$n $b | cut -d" " -f1,2) | awk '{n++; if($1!=$3||$2!=$4){d++; if(!f)f=n}} END{printf "%d frames compared, %d differ%s\n", n, d, d ? ", first at frame " f : ""; exit d>0}'
