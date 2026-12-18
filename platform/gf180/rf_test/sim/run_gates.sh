#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# run_gates.sh <outdir>: TB fault-injection gates: test bitstream (async + registered read: per-tile flags) and dump
# bitstream (raw contents); PASS/FAIL per case.
set -u
here=$(cd "$(dirname "$0")" && pwd); out=${1:?outdir}; mkdir -p "$out"
T=5; U=9            # fault tile (X4Y6, inside the Greyhound dead band) and swap partner
WINS=3
# name : plusargs : expected failing port (test) : dump-bad tiles (dump)
CASES=(
  "none::any:"
  "dead:+FAULT=1 +T=$T:AB:$T"
  "won:+FAULT=2 +T=$T:any:$T"
  "swap:+FAULT=3 +T=$T +U=$U:any:$T"
  "ad0:+FAULT=4 +T=$T:A:$T"
  "bd3:+FAULT=5 +T=$T:B:$T"
  "wa4:+FAULT=6 +T=$T:any:$T"
  "dead0:+FAULT=1 +T=0:AB:0"
  "dead11:+FAULT=1 +T=11:AB:11"
)
fail=0
for mode in "0 0 0" "1 1 0" "0 0 1"; do
  set -- $mode; tag=a$1b$2d$3
  iverilog -g2012 -P tb_rf_test.AREG=$1 -P tb_rf_test.BREG=$2 -P tb_rf_test.DUMP=$3 -o "$out/tb_$tag.vvp" \
    "$here/tb_rf_test.sv" "$here/../rtl/rf_test.sv" "$here/rf_model.v" || exit 1
  for c in "${CASES[@]}"; do
    IFS=: read -r name pa port dbad <<< "$c"
    hex=$out/${tag}_$name.hex
    (cd "$out" && vvp -n "tb_$tag.vvp" +OUT="$hex" +WINS=$WINS $pa > "${hex%.hex}.log")
    bad=$(grep -o '+T=[0-9]*' <<< "$pa" | cut -d= -f2)
    if [ "$3" = 1 ]; then ca="--bad= --port=any --dumps=$WINS --dumpbad=$dbad"; else ca="--bad=$bad --port=$port"; fi
    if python3 "$here/check.py" "$hex" --wins=$WINS $ca > "${hex%.hex}.chk"; then r=PASS; else r=FAIL; fail=1; fi
    printf '%-8s %-7s %s\n' "$tag" "$name" "$r"
  done
done
exit $fail
