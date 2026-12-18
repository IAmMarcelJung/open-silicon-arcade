#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# run_tests.sh <outdir>: RTL testbench (iverilog) + Pico script against the ILI9341 model; <outdir>/picture.png = what
# the panel should show (= ../expected.png).
set -u
here=$(cd "$(dirname "$0")" && pwd); out=${1:?outdir}; mkdir -p "$out"
fail=0
iverilog -g2012 -o "$out/tb.vvp" "$here/tb_lcd_test.sv" "$here/../rtl/lcd_test_top.sv" &&
  vvp -n "$out/tb.vvp" > "$out/tb.log" && grep -q "TB PASS" "$out/tb.log" && r=PASS || { r=FAIL; fail=1; }
echo "tb_lcd_test: $r"
python3 "$here/pico_mock.py" "$out/picture.png" > "$out/mock.log" 2>&1 && r=PASS || { r=FAIL; fail=1; }
echo "pico_mock: $r"
cmp -s "$out/picture.png" "$here/../expected.png" && r=SAME || { r=DIFFERS; fail=1; }
echo "picture vs expected.png: $r"
exit $fail
