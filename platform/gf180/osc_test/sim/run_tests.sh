#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# run_tests.sh <outdir>: RTL testbench (iverilog) + Pico script against the fake chip (normal and the leak fault).
set -u
here=$(cd "$(dirname "$0")" && pwd); out=${1:?outdir}; mkdir -p "$out"
fail=0
iverilog -g2012 -o "$out/tb.vvp" "$here/tb_osc_test.sv" "$here/../rtl/osc_test.sv" &&
  vvp -n "$out/tb.vvp" > "$out/tb.log" && grep -q "TB PASS" "$out/tb.log" && r=PASS || { r=FAIL; fail=1; }
echo "tb_osc_test: $r"
python3 "$here/pico_mock.py" > "$out/mock.log" 2>&1 && r=PASS || { r=FAIL; fail=1; }
echo "pico_mock: $r"
python3 "$here/pico_mock.py" leak > "$out/mock_leak.log" 2>&1 && r=PASS || { r=FAIL; fail=1; }
echo "pico_mock leak (control must FAIL): $r"
exit $fail
