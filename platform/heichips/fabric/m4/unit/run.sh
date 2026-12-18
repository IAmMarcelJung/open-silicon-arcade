#!/bin/bash
# M4 unit test: real ccx_mul behind the taped-out FazyRV wrapper (iverilog, flash/PSRAM models). Pass = out "PPPABOKDONE".
set -e
cd "$(dirname "$0")"
F=../../heichips25-fazyrv-exotiny
E=$F/FazyRV-ExoTiny
riscv-none-elf-gcc -march=rv32i -mabi=ilp32 -O2 -ffreestanding -nostdlib -T riscv.ld -Wl,--build-id=none \
  -o ccx_unit.elf start.S ccx_unit.c -lgcc
riscv-none-elf-objcopy -O binary ccx_unit.elf ccx_unit.bin
python3 $E/sim/firmware/makehex.py ccx_unit.bin 32768 > ccx_unit.hex
rm -f tb.vvp
iverilog -g2012 -DSIM -I $E/WdgRV/submodules/rggen-verilog-rtl/ -s ccx_unit_tb -o tb.vvp \
  $E/FazyRV/rtl/*.v $E/FazyRV/rtl/*.sv $E/rtl/*.sv $E/WdgRV/submodules/rggen-verilog-rtl/*.v \
  $E/WdgRV/rtl/wdg_top.v $E/WdgRV/rtl/cntr.v $E/WdgRV/rtl/fsm.v $E/WdgRV/rtl/reg/wdgrv_regs.v \
  $E/WdgRV/rtl/clkdiv.v $E/WdgRV/rtl/reset_ctrl.v $E/tb/spiflash.v $E/tb/qspi_psram.sv \
  $F/src/heichips25_fazyrv_exotiny.sv ${MUL_RTL:-../rtl/ccx_mul.sv} ../../heichips25-tapeout/ip/fabulous-tiles/primitives/FABULOUS_LC/yosys/primitives/prims.v ccx_unit_tb.sv > compile.log 2>&1 || { grep -i error compile.log; exit 1; }
timeout 1200 vvp -N tb.vvp +firmware=ccx_unit.hex | grep -E "out=|TIMEOUT|ccx cost|ERROR|rror:"
