#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# run_tests.sh <outdir>: pins file current, Pico code under MicroPython with a Pico-like heap (upy_check.py), RTL
# testbench (iverilog, random memory contents) checked by check.py, Pico runner + host reader against a fake chip per
# fault (pico_mock.py).
set -u
here=$(cd "$(dirname "$0")" && pwd); out=${1:?outdir}; mkdir -p "$out"
fail=0
UPY_HEAP=96K
python3 -I "$here/../syn/gen_pcf.py" | cmp -s - "$here/../syn/retention.pcf" && r=CURRENT || { r=STALE; fail=1; }
echo "syn/retention.pcf (gen_pcf.py): $r"
upy=(micropython); command -v micropython > /dev/null || upy=(nix shell nixpkgs#micropython -c micropython)
(cd "$here/../pico" && "${upy[@]}" -X heapsize="$UPY_HEAP" "$here/upy_check.py") > "$out/upy.log" 2>&1 &&
  grep -q "UPY CHECK PASS" "$out/upy.log" && r=PASS || { r=FAIL; fail=1; }
echo "MicroPython heap $UPY_HEAP (upy_check.py): $r"
iverilog -g2012 -o "$out/tb.vvp" "$here/tb_retention.sv" "$here/prims_sim.v" "$here/../rtl/retention_top.sv" \
  "$here/../rtl/retention.sv" &&
  vvp -n "$out/tb.vvp" +OUT="$out/tb.txt" > "$out/tb.log" &&
  grep -q "TB PASS" "$out/tb.log" && python3 -I "$here/check.py" "$out/tb.txt" > "$out/check.log" 2>&1 &&
  r=PASS || { r=FAIL; fail=1; }
echo "tb_retention + check: $r ($(tail -1 "$out/check.log" 2>/dev/null | cut -c1-160))"
for f in none blank foreign decay crc nowrite chain; do
  d="$out/mock_$f"
  python3 -I "$here/pico_mock.py" "$d" "$f" > "$out/mock_$f.log" 2>&1 && r=PASS || { r=FAIL; fail=1; }
  echo "pico_mock fault = $f: $r ($(tail -1 "$out/mock_$f.log"))"
done
exit $fail
