#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# run_tests.sh <outdir> [predict.json]: generated probe RTL current, RTL testbench (iverilog, zero-delay cells, injected
# tap failures) checked by check.py, Pico runner under MicroPython with a small heap, Pico runner + host reader against a
# fake chip (k = 0, 0.3, 1; CRC fault; runner peak heap).
set -u
here=$(cd "$(dirname "$0")" && pwd); out=${1:?outdir}; mkdir -p "$out"
pred=${2:-$(ls "$here"/../../../../bitstreams/gf180/skew-*/predict.json | head -1)}
fail=0
UPY_HEAP=64K
python3 -I "$here/../syn/gen_probe.py" | cmp -s - "$here/../rtl/skew_probe.sv" && r=CURRENT || { r=STALE; fail=1; }
echo "rtl/skew_probe.sv (gen_probe.py): $r"
python3 -I "$here/../syn/gen_pcf.py" | cmp -s - "$here/../syn/skew_test.pcf" && r=CURRENT || { r=STALE; fail=1; }
echo "syn/skew_test.pcf (gen_pcf.py): $r"
python3 -I "$here/../tools/gen_plan.py" | cmp -s - "$here/../pico/skew_plan.txt" && r=CURRENT || { r=STALE; fail=1; }
echo "pico/skew_plan.txt (gen_plan.py): $r"
# real MicroPython with a heap below the Pico's free RAM (~240 KB): plan + decoder must fit
upy=(micropython); command -v micropython > /dev/null || upy=(nix shell nixpkgs#micropython -c micropython)
(cd "$here/../pico" && "${upy[@]}" -X heapsize="$UPY_HEAP" "$here/upy_heap.py") > "$out/upy.log" 2>&1 &&
  grep -q "UPY HEAP PASS" "$out/upy.log" && r=PASS || { r=FAIL; fail=1; }
echo "MicroPython heap $UPY_HEAP (upy_heap.py): $r"
iverilog -g2012 -o "$out/tb.vvp" "$here/tb_skew_test.sv" "$here/prims_sim.v" "$here/../rtl/skew_test_top.sv" \
  "$here/../rtl/skew_ctrl.sv" "$here/../rtl/skew_probe.sv" &&
  vvp -n "$out/tb.vvp" +OUT="$out/frames.txt" > "$out/tb.log" && grep -q "TB PASS" "$out/tb.log" &&
  python3 -I "$here/check.py" "$out/frames.txt" > "$out/check.log" 2>&1 && r=PASS || { r=FAIL; fail=1; }
echo "tb_skew_test + check: $r"
for a in "0 1.0" "0.3 1.0" "1.0 0.97" "0.3 1.03 crc"; do
  # shellcheck disable=SC2086
  python3 -I "$here/pico_mock.py" "$pred" "$out" $a > "$out/mock.log" 2>&1 && r=PASS || { r=FAIL; fail=1; }
  echo "pico_mock k s fault = $a: $r ($(sed 's/.*fit FIT[^:]*: //; s/ (silicon[^,]*//; s/ (clock[^)]*)//' "$out/mock.log"))"
done
exit $fail
