#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# run_tests.sh <outdir>: RTL testbench (iverilog, Doom's gf_periph, short waits, 3 reports) checked against the model
# (<outdir>/frame<N>.png = the panel picture), the Pico CRC table is current, Pico script against a fake fabric.
set -u
here=$(cd "$(dirname "$0")" && pwd); out=${1:?outdir}; mkdir -p "$out"
periph=$(echo "$here"/../../../../bitstreams/gf180/doom_dec-1dee29ee/rtl/gf_periph.sv)
WAIT_PRE=2          # sim: 3 waits of 4 x 76800 clk
REPORTS=3           # start-up + 2 frames
fail=0
iverilog -g2012 -P tb.WAIT_PRE=$WAIT_PRE -o "$out/tb.vvp" "$here/tb_lcd_rtl.sv" "$here/../rtl/lcd_rtl_top.sv" \
  "$here/../rtl/lcd_rtl_seq.sv" "$periph" &&
  vvp -n "$out/tb.vvp" +OUT="$out/cap.txt" +REPORTS=$REPORTS > "$out/tb.log" && grep -q "TB PASS" "$out/tb.log" &&
  python3 -I "$here/check.py" "$out/cap.txt" "$out" > "$out/check.log" 2>&1 && r=PASS || { r=FAIL; fail=1; }
echo "tb_lcd_rtl + check: $r"
python3 -I "$here/lcd_rtl_model.py" crc-table | cmp -s - "$here/../pico/lcd_rtl_crc.py" && r=CURRENT || { r=STALE; fail=1; }
echo "pico/lcd_rtl_crc.py: $r"
python3 -I "$here/pico_mock.py" > "$out/mock.log" 2>&1 && r=PASS || { r=FAIL; fail=1; }
echo "pico_mock: $r"
exit $fail
