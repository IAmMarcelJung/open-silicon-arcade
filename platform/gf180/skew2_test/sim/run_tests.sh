#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# run_tests.sh <outdir> [v2 predict.json] [v2b predict.json]: per variant (v2, v2b): generated RTL current, RTL
# testbench (iverilog, zero-delay cells, ring stages with a delay, injected faults) checked by check.py, Pico runner
# under MicroPython with a small heap; then the Pico runner + host reader against a fake chip (sim/pico_mock.py cases,
# variant=<v> picks the predict.json; CRC fault; runner peak heap).
set -u
here=$(cd "$(dirname "$0")" && pwd); out=${1:?outdir}; mkdir -p "$out"
pkgs=$here/../../../../bitstreams/gf180
declare -A pred=([v2]=${2:-$(ls "$pkgs"/skew2-*/predict.json 2>/dev/null | head -1)}
                 [v2b]=${3:-$(ls "$pkgs"/skew2b-*/predict.json 2>/dev/null | head -1)})
declare -A gen_tag=([v2]=skew2 [v2b]=skew2b)
declare -A tb_def=([v2]="" [v2b]="-DTB_N_MODES=16 -DTB_W_S1U=6")
fail=0
UPY_HEAP=64K
RING_DLY_V=10.0     # ns per ring V stage in the testbench (period 480 ns at 24 stages)
RING_DLY_L=20.0     # ns per ring L stage (period 640 ns at 16 stages)
gen=$here/../syn/gen_probe.py
upy=(micropython); command -v micropython > /dev/null || upy=(nix shell nixpkgs#micropython -c micropython)
cp "$here/../../skew_test/pico/skew_plan.txt" "$out/"
for v in v2 v2b; do
  o=$out/$v; mkdir -p "$o"; g=${gen_tag[$v]}
  export SKEW2_VARIANT=$v
  python3 -I "$gen" | cmp -s - "$here/../rtl/${g}_probe.sv" && r=CURRENT || { r=STALE; fail=1; }
  echo "$v rtl/${g}_probe.sv (gen_probe.py): $r"
  python3 -I "$gen" --modes | cmp -s - "$here/../rtl/${g}_modes.sv" && r=CURRENT || { r=STALE; fail=1; }
  echo "$v rtl/${g}_modes.sv (gen_probe.py --modes): $r"
  # real MicroPython with a heap below the Pico's free RAM (~240 KB): plan + decoder + runner must fit
  (cd "$here/../pico" && "${upy[@]}" -X heapsize="$UPY_HEAP" "$here/upy_heap.py" "$out/skew_plan.txt" "$v") \
    > "$o/upy.log" 2>&1 && grep -q "UPY HEAP PASS" "$o/upy.log" && r=PASS || { r=FAIL; fail=1; }
  echo "$v MicroPython heap $UPY_HEAP (upy_heap.py): $r"
  python3 -I "$gen" --ring-cells | awk -v v="$RING_DLY_V" -v l="$RING_DLY_L" \
    '{ printf "  defparam dut.p.%s.DLY = %s;\n", $1, ($2 == "V" ? v : l) }' > "$o/ring_dly.vh"
  # shellcheck disable=SC2086
  iverilog -g2012 ${tb_def[$v]} -I "$o" -o "$o/tb.vvp" "$here/tb_skew2.sv" "$here/prims_sim.v" \
    "$here/../rtl/skew2_test_top.sv" "$here/../rtl/skew2_ctrl.sv" "$here/../rtl/${g}_modes.sv" \
    "$here/../rtl/${g}_probe.sv" &&
    vvp -n "$o/tb.vvp" +OUT="$o/frames.txt" +CTL="$o/ctl.txt" > "$o/tb.log" && grep -q "TB PASS" "$o/tb.log" &&
    python3 -I "$here/check.py" "$o/frames.txt" "$o/ctl.txt" "$RING_DLY_V" "$RING_DLY_L" > "$o/check.log" 2>&1 &&
    r=PASS || { r=FAIL; fail=1; }
  echo "$v tb_skew2 + check: $r"
done
unset SKEW2_VARIANT
while read -r name args; do
  v=$(sed -n 's/.*variant=\([^ ]*\).*/\1/p' <<< "$args"); v=${v:-v2}
  if [ -z "${pred[$v]}" ]; then
    echo "pico_mock $name: no $v predict.json (build the package first)"; fail=1; continue
  fi
  # shellcheck disable=SC2086
  python3 -I "$here/pico_mock.py" "${pred[$v]}" "$out" "$name" $args > "$out/mock_$name.log" 2>&1 && r=PASS ||
    { r=FAIL; fail=1; }
  echo "pico_mock $name: $r ($(head -1 "$out/mock_$name.log" | sed 's/.*crc errors //'))"
done < "$here/mock_cases.txt"
exit $fail
