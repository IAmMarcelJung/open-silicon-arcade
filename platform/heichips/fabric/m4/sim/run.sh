#!/bin/bash
# M4 full-chip RTL sim (iverilog): bitstream via passive SPI, ExoTiny boots m4_test from the flash model.
# Usage: run.sh [extra vvp plusargs, e.g. +vcd]
set -e
cd "$(dirname "$0")"
T=$(realpath ../../heichips25-tapeout)
PDK=${PDK_ROOT:-$HOME/.ciel}/ihp-sg13g2/libs.ref
F=$T/ip/user_projects/heichips25-fazyrv-exotiny
X=$F/FazyRV-ExoTiny
BIT=${BIT:-../fabric/doom_m4.bit}
make -s m4_test.hex
[ -f ../../m2/build/fabgen/tiles.f ] || { echo "run m2/tools/gen_tiles.py first"; exit 1; }
SRC=(
  m4_tb.v
  $PDK/sg13g2_stdcell/verilog/sg13g2_stdcell.v $PDK/sg13g2_stdcell/verilog/sg13g2_udp.v
  $PDK/sg13g2_sram/verilog/RM_IHPSG13_1P_512x32_c2_bm_bist.v
  $PDK/sg13g2_sram/verilog/RM_IHPSG13_1P_core_behavioral_bm_bist.v
  build/sg13g2_io.v   # PDK IO models + padbare port on IOPadAnalog (HeiChips PDK branch)
  $T/ip/alignment_mark/vh/alignment_mark.v
  $T/ip/logo_fabulous/vh/logo_fabulous.v $T/ip/logo_heichips/vh/logo_heichips.v $T/ip/logo_credits/vh/logo_credits.v
  $T/ip/bondpad_70x70_novias/vh/bondpad_70x70_novias.v
  $(ls $T/ip/fabulous-tiles/primitives/*/fabulous/*.v)
  $(sed "s|^|../../m2/build/fabgen/|" ../../m2/build/fabgen/tiles.f)   # tools/gen_tiles.py (spec-checked vs tapeout)
  $T/ip/fabulous-tiles/models_pack.v $T/ip/fabulous-tiles/custom.v
  ../../m2/build/fabgen/classic_fabric_heichips25.v
  $T/src/heichips25_top.v $T/src/heichips25_core.sv $T/src/fabric_wrapper.sv
  $T/ip/fabric_config/fabric_config.sv $T/ip/fabric_config/fabric_spi_controller.sv
  $T/ip/fabric_config/fabric_spi_receiver.sv
  # real FazyRV ExoTiny RTL instead of the blackbox; other projects stay blackboxes
  build/bb_others.v
  $F/src/heichips25_fazyrv_exotiny.sv
  $X/FazyRV/rtl/*.v $X/FazyRV/rtl/*.sv $X/rtl/*.sv $X/WdgRV/submodules/rggen-verilog-rtl/*.v
  $X/WdgRV/rtl/wdg_top.v $X/WdgRV/rtl/cntr.v $X/WdgRV/rtl/fsm.v $X/WdgRV/rtl/reg/wdgrv_regs.v
  $X/WdgRV/rtl/clkdiv.v $X/WdgRV/rtl/reset_ctrl.v
  $X/tb/spiflash.v $X/tb/qspi_psram.sv
)
B=${BUILD_DIR:-build}
mkdir -p build $B
sed 's/module sg13g2_IOPadAnalog (pad, padres,/module sg13g2_IOPadAnalog (pad, padres, padbare,/; /^module sg13g2_IOPadAnalog/a\\tinout padbare;' $PDK/sg13g2_io/verilog/sg13g2_io.v > build/sg13g2_io.v
# blackbox list minus FazyRV
python3 - "$T/ip/user_projects/bb_user_projects.v" build/bb_others.v <<'PY'
import re, sys
src = open(sys.argv[1]).read()
mods = re.findall(r'(module\s+(\w+).*?endmodule)', src, re.S)
open(sys.argv[2], 'w').write('\n'.join(m for m, n in mods if n != 'heichips25_fazyrv_exotiny') + '\n')
PY
if [ -z "$NO_BUILD" ]; then
  rm -f $B/m4_tb.vvp
  iverilog -g2012 -DSIM -DFUNCTIONAL -s m4_tb -o $B/m4_tb.vvp -I $X/WdgRV/submodules/rggen-verilog-rtl/ "${SRC[@]}" > $B/compile.log 2>&1 \
    || { grep -v "sorry\|warning\|Pruning\|note:" $B/compile.log | head -20; exit 1; }
fi
[ -n "$COMPILE_ONLY" ] && exit 0
vvp -N $B/m4_tb.vvp +bitstream=$BIT +firmware=m4_test.hex "$@"
