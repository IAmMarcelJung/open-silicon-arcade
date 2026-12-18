#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# run_sim.sh <outdir>: pr_test RTL (A and B) -> UART stream -> check.py; PASS/FAIL per variant.
set -u
here=$(cd "$(dirname "$0")" && pwd); out=${1:?outdir}; mkdir -p "$out"
lut=$here/lut4_model.v
BUSY_CLKS=1234; NLOADS=3    # = tb_pr_test.sv
fail=0
for v in A B; do
  vv=0; [ $v = B ] && vv=1
  iverilog -g2012 -P tb_pr_test.VARIANT=$vv -o "$out/tb_$v.vvp" "$here/tb_pr_test.sv" "$here/../rtl/pr_test.sv" \
    "$lut" || exit 1
  (cd "$out" && vvp -n "tb_$v.vvp" +OUT="$out/uart_$v.hex" > "$out/sim_$v.log")
  if python3 "$here/check.py" "$out/uart_$v.hex" $v $BUSY_CLKS $NLOADS > "$out/check_$v.log"; then r=PASS
  else r=FAIL; fail=1; fi
  echo "pr_test $v: $r ($(head -1 "$out/check_$v.log"))"
done
exit $fail
