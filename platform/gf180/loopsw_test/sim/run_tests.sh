#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# run_tests.sh <outdir> [predict.json]: generated files current (ruler, pins, blank loop paths, clock plan), RTL testbench (iverilog, zero-delay cells, RegFile
# port B with a read delay so the loop rings) checked by check.py for loopsw, loopsw_scope (SCOPE = 1) and
# loopsw_scope_reg (+ BD_REG = 1), Pico runner under MicroPython with a small heap, reader onsets on synthetic sweeps
# (read_check.py), Pico runner + host reader against a fake chip (no effect, 1 and 5 ns effects, dead W_en, upset
# contents, CRC errors), pico/loopsw_scope.py against the fake chip with each package's predict.json.
set -u
here=$(cd "$(dirname "$0")" && pwd); out=${1:?outdir}; mkdir -p "$out"
pred=${2:-$(ls "$here"/../../../../bitstreams/gf180/loopsw-*/predict.json | head -1)}
fail=0
UPY_HEAP=64K
PLAN_ARGS=(--f-lo 3500000 --f-hi 12400000)    # = pico/loopsw_run.py PLAN_FILE
gen() {   # gen <name> <expected file> <command...>
  local name=$1 want=$2; shift 2
  "$@" | cmp -s - "$want" && r=CURRENT || { r=STALE; fail=1; }
  echo "$name: $r"
}
gen "rtl/loopsw_ruler.sv (gen_ruler.py)" "$here/../rtl/loopsw_ruler.sv" python3 -I "$here/../syn/gen_ruler.py"
gen "syn/loopsw_test.pcf (gen_pcf.py)" "$here/../syn/loopsw_test.pcf" python3 -I "$here/../syn/gen_pcf.py"
gen "syn/loopsw_scope.pcf (gen_pcf.py --scope)" "$here/../syn/loopsw_scope.pcf" python3 -I "$here/../syn/gen_pcf.py" --scope
fab="$here/../../../../bitstreams/gf180/fabric/fabulous"
gen "syn/loop_paths.json (loopsw_lock.py, blank fabric)" "$here/../syn/loop_paths.json" python3 -I \
  "$here/../tools/loopsw_lock.py" "$fab/.FABulous/bel.v3.txt" "$fab/.FABulous/pips.txt" "$fab/bitStreamSpec.bin"
gen "pico/loopsw_plan.txt (skew gen_plan.py)" "$here/../pico/loopsw_plan.txt" \
  python3 -I "$here/../../skew_test/tools/gen_plan.py" "${PLAN_ARGS[@]}"
upy=(micropython); command -v micropython > /dev/null || upy=(nix shell nixpkgs#micropython -c micropython)
(cd "$here/../pico" && "${upy[@]}" -X heapsize="$UPY_HEAP" "$here/upy_heap.py") > "$out/upy.log" 2>&1 &&
  grep -q "UPY HEAP PASS" "$out/upy.log" && r=PASS || { r=FAIL; fail=1; }
echo "MicroPython heap $UPY_HEAP (upy_heap.py): $r"
n=$(python3 -I "$here/check.py" --sets "$out/sets.hex")
for v in "0 0" "1 0" "1 1"; do   # SCOPE BD_REG: loopsw, loopsw_scope, loopsw_scope_reg (in parallel)
  set -- $v; d="$out/tb_s$1_r$2"; mkdir -p "$d"
  { iverilog -g2012 -P tb_loopsw.SCOPE="$1" -P tb_loopsw.BD_REG="$2" -o "$d/tb.vvp" "$here/tb_loopsw.sv" \
      "$here/prims_sim.v" "$here/../rtl/loopsw_top.sv" "$here/../rtl/loopsw_ctrl.sv" "$here/../rtl/loopsw_ruler.sv" &&
    vvp -n "$d/tb.vvp" +OUT="$d/tb.txt" +SETS="$out/sets.hex" +NSETS="$n" > "$d/tb.log"; } &
done
wait
for v in "0 0" "1 0" "1 1"; do
  set -- $v; d="$out/tb_s$1_r$2"
  grep -q "TB PASS" "$d/tb.log" && python3 -I "$here/check.py" "$d/tb.txt" > "$d/check.log" 2>&1 &&
    r=PASS || { r=FAIL; fail=1; }
  echo "tb_loopsw SCOPE $1 BD_REG $2 + check: $r ($(tail -1 "$d/check.log" 2>/dev/null | cut -c1-160))"
done
python3 -I "$here/read_check.py" > "$out/read.log" 2>&1 && r=PASS || { r=FAIL; fail=1; }
echo "reader onsets (read_check.py): $r ($(tail -1 "$out/read.log"))"
for a in "0" "1" "5" "0 nowrite" "0 upset" "0 crc"; do
  d="$out/mock_${a// /_}"; mkdir -p "$d"
  # shellcheck disable=SC2086
  python3 -I "$here/pico_mock.py" "$pred" "$d" $a > "$d/mock.log" 2>&1 && r=PASS || { r=FAIL; fail=1; }
  echo "pico_mock delta fault = $a: $r ($(tail -1 "$d/mock.log"))"
done
for p in "$pred" "$here"/../../../../bitstreams/gf180/loopsw_scope*-*/predict.json; do
  k=$(basename "$(dirname "$p")"); d="$out/mock_scope_$k"; mkdir -p "$d"
  python3 -I "$here/pico_mock.py" "$p" "$d" 0 scope > "$d/mock.log" 2>&1 && r=PASS || { r=FAIL; fail=1; }
  echo "pico_mock loopsw_scope.py, $k: $r ($(tail -1 "$d/mock.log"))"
done
exit $fail
