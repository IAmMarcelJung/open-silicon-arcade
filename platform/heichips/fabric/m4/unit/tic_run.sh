#!/bin/bash
# tic_counter unit test (iverilog). Pass = "TIC PASS".
set -e
cd "$(dirname "$0")"
rm -f tic.vvp
iverilog -g2012 -s tic_tb -o tic.vvp ${TIC_RTL:-../rtl/tic_counter.sv} tic_tb.sv
vvp -N tic.vvp | grep -E "TIC|ERROR"
