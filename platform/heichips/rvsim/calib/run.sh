#!/bin/bash
# Calibration: the fazy_bench kernels relinked to the Greyhound map (RAM -> PSRAM 0x20000000, UART 0x30000004);
# the 'A'..'E' UART window under rvsim -x must equal the ExoTiny RTL cycles (fazy_bench/run.sh BENCH lines).
set -e
cd "$(dirname "$0")"
declare -A RTL=([K_COL]=39233 [K_SPAN]=88635 [K_MUL]=637680 [K_ISA]=14494)   # fazy_bench RTL, 2026-11-17
for k in K_COL K_SPAN K_MUL K_ISA; do
  riscv-none-elf-gcc -march=rv32i -mabi=ilp32 -O2 -ffreestanding -nostdlib -D$k -T riscv.ld -Wl,--build-id=none \
    -o $k.elf start.S bench.c isa.S -lgcc
  riscv-none-elf-objcopy -O binary $k.elf $k.bin
  log=$(../rvsim -xu -q -t 50 $k.bin 2>&1 || true)   # ends on the time limit (final idle loop)
  a=$(sed -n "s/.*uart 'A' at cycle \([0-9]*\)/\1/p" <<<"$log" | tail -1)
  e=$(sed -n "s/.*uart 'E' at cycle \([0-9]*\)/\1/p" <<<"$log" | tail -1)
  printf "%-7s rvsim %7d  RTL %7d  err %+.2f%%\n" $k $((e - a)) ${RTL[$k]} $(echo "100*($e-$a-${RTL[$k]})/${RTL[$k]}" | bc -l)
done
# -xm: the unmodified ExoTiny-map binaries from fazy_bench (char-out 0x2000000C). fazy_bench (the ExoTiny RTL
# benchmark build) is not part of this repository: put its K_*.bin in FAZY_BENCH, else this part is skipped.
FAZY_BENCH=${FAZY_BENCH:-../../fazy_bench}
[ -d "$FAZY_BENCH" ] || { echo "-xm part skipped: no fazy_bench binaries in $FAZY_BENCH"; exit 0; }
for k in K_COL K_SPAN K_MUL K_ISA; do
  log=$(../rvsim -xm -xu -q -t 50 "$FAZY_BENCH/$k.bin" 2>&1 || true)
  a=$(sed -n "s/.*uart 'A' at cycle \([0-9]*\)/\1/p" <<<"$log" | tail -1)
  e=$(sed -n "s/.*uart 'E' at cycle \([0-9]*\)/\1/p" <<<"$log" | tail -1)
  printf "%-7s -xm rvsim %7d  RTL %7d  err %+.2f%%\n" $k $((e - a)) ${RTL[$k]} $(echo "100*($e-$a-${RTL[$k]})/${RTL[$k]}" | bc -l)
done
