#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# run_tests.sh <outdir>: the decoder Pmod loader (iverilog, flash + PSRAM models), committed pcf = gen_pcf.py output,
# Pico scripts against the chip models (pico_mock.py), flash.sh with a stub mpremote (loader, IDs only / write).
set -u
here=$(cd "$(dirname "$0")" && pwd); out=${1:?outdir}; mkdir -p "$out"
rtl=$here/../rtl syn=$here/../syn
fail=0
res() { if [ "$1" = 0 ]; then echo "$2: PASS"; else echo "$2: FAIL"; fail=1; fi; }

iverilog -g2012 -o "$out/tb.vvp" "$here/tb_flash_loader.sv" "$rtl/flash_loader_dec_top.sv" "$rtl/flash_loader_top.sv" &&
  vvp -n "$out/tb.vvp" > "$out/tb.log" && grep -q "TB PASS" "$out/tb.log"; res $? tb_flash_loader_dec
python3 -B "$syn/gen_pcf.py" | cmp -s - "$syn/flash_loader_dec.pcf"; res $? "flash_loader_dec.pcf = gen_pcf.py"
python3 "$here/pico_mock.py" > "$out/mock.log" 2>&1; res $? pico_mock

# stub mpremote: mount DIR exec CODE -> loader md5 + the call
stub=$out/mpremote_stub
printf '#!/bin/sh\nmd5sum < "$2/flash_loader.bit" | cut -c1-8\necho "$4"\n[ ! -e "$2/image.bin" ] || echo image\n' > "$stub"
chmod +x "$stub"
pkgs=$here/../../../../bitstreams/gf180
md5() { md5sum < "$(echo "$pkgs"/$1-*/$1.bit)" | cut -c1-8; }
img=$out/image.bin; echo x > "$img"
check_sh() {   # ARG want-call want-image
    local got; got=$(MPREMOTE=$stub "$here/../flash.sh" "$1" 2>&1 | tr '\n' ' ')
    [ "$got" = "$(md5 flash_loader_dec) import flash_pmod; $2 $3" ]; res $? "flash.sh $(basename -- "$1")"
}
check_sh --id "flash_pmod.check()" ""
check_sh "$img" "flash_pmod.run('image.bin')" "image "
exit $fail
