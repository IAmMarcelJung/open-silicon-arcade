#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# run_tests.sh <outdir> [design.json]: upstream testbenches as shipped, the packaged top (RTL, real constants, init +
# 2 frames) against the model, the Pico CRC table is current, the Pico script against fake registers. With the
# post-synthesis netlist (build.sh work dir: build/bounce-*/design.json) also the gate-level run, bit-exact (~3 min).
set -u
here=$(cd "$(dirname "$0")" && pwd); out=${1:?outdir}; net=${2:-}; mkdir -p "$out"
rtl=$here/../rtl; up=$here/upstream; prims=$here/../../../../bitstreams/gf180/fabric/primitives/prims.v
FRAMES=2
fail=0
iverilog -g2005 -o "$out/up_st7735" "$up/tb_st7735.v" "$rtl/st7735_controller.v" "$rtl/video_generator_bounce.v" &&
  vvp -n "$out/up_st7735" | grep -q "^PASS" && r=PASS || { r=FAIL; fail=1; }
echo "upstream tb_st7735: $r"
iverilog -g2005 -o "$out/up_bounce" "$up/tb_bounce.v" "$rtl/video_generator_bounce.v" &&
  vvp -n "$out/up_bounce" | grep -q "^PASS" && r=PASS || { r=FAIL; fail=1; }
echo "upstream tb_bounce: $r"
iverilog -g2012 -o "$out/tb.vvp" "$here/tb_bounce_top.sv" "$rtl"/*.v &&
  vvp -n "$out/tb.vvp" +OUT="$out/cap.txt" +FRAMES=$FRAMES > "$out/tb.log" && grep -q "TB PASS" "$out/tb.log" &&
  python3 -I "$here/bounce_model.py" check "$out/cap.txt" "$up/tb_st7735.v" --rtl > "$out/check.log" 2>&1 &&
  r=PASS || { r=FAIL; fail=1; }
echo "tb_bounce_top (RTL) + model: $r"
python3 -I "$here/bounce_model.py" crc-table | cmp -s - "$here/../pico/bounce_crc.py" && r=CURRENT || { r=STALE; fail=1; }
echo "pico/bounce_crc.py: $r"
python3 -I "$here/pico_mock.py" > "$out/mock.log" 2>&1 && r=PASS || { r=FAIL; fail=1; }
echo "pico_mock: $r"
if [ -n "$net" ]; then
  python3 -I "$here/gl_prims.py" "$prims" > "$out/simprims.v" &&
    yosys -q -p "read_json $net; write_verilog -noattr $out/net.v" &&
    iverilog -g2012 -o "$out/gl.vvp" "$here/tb_bounce_top.sv" "$out/net.v" "$out/simprims.v" &&
    vvp -n "$out/gl.vvp" +OUT="$out/gl_cap.txt" +FRAMES=$FRAMES > "$out/gl.log" && grep -q "TB PASS" "$out/gl.log" &&
    python3 -I "$here/bounce_model.py" check "$out/gl_cap.txt" "$up/tb_st7735.v" > "$out/gl_check.log" 2>&1 &&
    r=PASS || { r=FAIL; fail=1; }
  echo "gate-level netlist + model (bit-exact): $r"
fi
exit $fail
