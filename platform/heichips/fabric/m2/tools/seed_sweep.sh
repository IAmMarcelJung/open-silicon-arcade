#!/bin/bash
# Route doom_mvp with several nextpnr seeds; print worst/total QSPI mux stages per seed (fewest = best).
# Run inside the tapeout user_designs nix-shell. Usage: [FABDIR=dir DESIGN=name] seed_sweep.sh [first] [last]
set -e
T=$(realpath "$(dirname "$0")")
cd "${FABDIR:-$T/../fabric}"
D=${DESIGN:-doom_mvp}
FAB=$(realpath $T/../../heichips25-tapeout/user_designs/fabrics/classic_fabric_heichips25/macro/ihp-sg13g2/fabulous)
mkdir -p ../build/seeds
for s in $(seq ${1:-1} ${2:-20}); do
  FAB_ROOT=$FAB nextpnr-generic --uarch fabulous --json $D.json --write ../build/seeds/s$s.json \
    -o fasm=../build/seeds/s$s.fasm --seed $s --timing-allow-fail -o pcf=$(realpath constraints.pcf) \
    --log ../build/seeds/s$s.log >/dev/null 2>&1 || { echo "seed $s failed"; continue; }
  python3 $T/hops.py ../build/seeds/s$s.json | awk -v s=$s '
    $1 ~ /^(sck|cs_rom|cs_ram|sdi|sdo|sdoen)/ { if ($2 > m) m = $2; t += $2 }
    END { printf "seed %2d worst %2d total %3d\n", s, m, t }'
done
