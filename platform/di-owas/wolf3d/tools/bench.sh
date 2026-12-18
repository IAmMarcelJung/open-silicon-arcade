#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# bench.sh <name> [make vars...]: attract demos (DEMOTEST=1 DEMO_NOWAIT=1 WOLF_INPUT=0) in owsim, two builds:
# t = FRAME_LOG=10 timing, c = FRAME_CRC=5 checksums. Output in bench/<name>/: {t,c}/ builds, t.out c.out (UART),
# t.err (owsim stats + profile), c.log (FC lines up to frame CRC_TO=300, compared with bench/base/c.log).
# Measure window: shown frames FROM..TO (env, default 20..300). SIM_S = simulated seconds (default 400).
D=$(cd "$(dirname "$0")/.." && pwd); cd $D
OWSIM=${OWSIM:?set OWSIM to the owsim binary (DI-OWAS instruction-set simulator, not in this repository)}
N=$1; shift
O=bench/$N; mkdir -p $O
FROM=${FROM:-20}; TO=${TO:-300}; SIM_S=${SIM_S:-400}
VS=${ONLY:-t c}
for v in $VS; do
  if [ $v = t ]; then F="FRAME_LOG=10 FRAME_CRC=0"; else F="FRAME_LOG=0 FRAME_CRC=5"; fi
  if ! make -s -j8 BUILD=$O/$v DEMOTEST=1 DEMO_NOWAIT=1 WOLF_INPUT=0 $F "$@" $O/$v/wolf3d.bin > $O/$v.build.log 2>&1; then
    echo "$N: BUILD FAILED ($v): $(grep -m1 -i 'error' $O/$v.build.log)"; exit 1
  fi
  riscv-none-elf-nm -n $O/$v/wolf3d.elf | grep -v " __sram0_" > $O/$v/wolf3d.syms
done
for v in $VS; do
  ( $OWSIM -s $O/$v/wolf3d.syms -m $((SIM_S * 50000000)) -p 40 $OWSIM_ARGS $O/$v/wolf3d.bin \
      > $O/$v.out 2> $O/$v.err; echo "EXIT=$?" >> $O/$v.err ) &
done
wait
if [ -e $O/c.out ]; then
  awk -v b=${CRC_TO:-300} '/^FC/{gsub("\r",""); if ($2 <= b) print}' $O/c.out > $O/c.log
  if [ "$N" != base ]; then
    cmp -s $O/c.log bench/base/c.log && echo "$N: frame CRCs match base ($(wc -l < $O/c.log) lines)" \
      || echo "$N: FRAME CRCs DIFFER ($(wc -l < $O/c.log) vs $(wc -l < bench/base/c.log) lines)"
  fi
fi
if [ -e $O/t.out ]; then
  awk -v a=$FROM -v b=$TO '/^FT/{gsub("\r",""); if ($2 > a && $2 <= b) { f += $3; c += $4 } }
    END { if (f) printf "'$N': frames %d..%d: %.4f s/frame (%.2f fps)\n", a, b, c / f / 5e7, 5e7 * f / c;
          else print "'$N': no FT lines in the window" }' $O/t.out
  grep -m1 FATAL $O/t.err || true
fi
