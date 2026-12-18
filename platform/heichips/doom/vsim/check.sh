#!/bin/bash
# RTL vs rvsim: run ../doom-full.bin in the Verilator ExoTiny model and in rvsim -xm for CYCLES clocks, then
# compare per-frame LCD hashes and frame-to-frame cycle counts (constant offset = first-fetch SPI command).
# Usage: ./check.sh [cycles]   (default 2.5e9 = 100 s @25 MHz, ~8 min)
set -e
cd "$(dirname "$0")"
CYC=${1:-2500000000}
E=../doom.elf
K=0x$(riscv-none-elf-nm $E | awk '$3=="gametic"{print $1}')
M=0x$(riscv-none-elf-nm $E | awk '$3=="I_FinishUpdate"{print $1}')
F_SIM=25000000
MS=$((CYC * 1000 / F_SIM))
make -s
mkdir -p run
../../rvsim_exotiny/rvsim -xm -q -t $MS -f $F_SIM -m $M -K $K -H run/rvsim.h ../doom-full.bin 2>/dev/null || true
./obj/Vexo_vtop ../doom-full.bin -m $M -K $K -H run/rtl.h -c $CYC -F run/rtl_final.ppm > run/console.txt 2> run/log.txt
n=$(wc -l < run/rtl.h)
paste -d' ' <(head -$n run/rtl.h) <(head -$n run/rvsim.h) | awk '{n++; if($1!=$4||$2!=$5){h++; if(!fh)fh=n}
  d=$3-$6; if(n==1)d0=d; if(d!=d0){c++; if(!fc)fc=n}}
  END{printf "%d frames: %d hash diffs%s, cycle offset %d, %d cycle diffs%s\n", n, h, h?" (first "fh")":"", d0, c,
  c?" (first "fc")":""; exit (h||c||!n)}'
