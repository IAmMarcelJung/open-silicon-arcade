#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# build.sh [PKG...]: rebuild pinned bitstreams from their rtl/ and check the headers against SHA256SUMS.
# Run inside `nix develop .#greyhound` (yosys, nextpnr, python3 + fasm). Flow files: fabric/ (GREYHOUND_FLOW overrides).
# No PKG = all. Work dirs: build/<pkg>/ (gitignored); OUT=<dir> to build elsewhere, JOBS=<n> packages in parallel.
#
# The work dir mirrors greyhound-ihp-bringup user_designs: rtl/ copied, fabulous/ techmap/ primitives/ memlib/
# scripts/ and makefile.include linked to fabric/. Yosys names cells after the source paths
# given on its command line (e.g. `icache_fb.sv:469`), so the relative layout must stay as it is.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
FLOW=${GREYHOUND_FLOW:-$HERE/fabric}
OUT=${OUT:-$HERE/build}
FLOW_DIRS="fabulous techmap primitives memlib scripts"
# unused pads high-Z on the routed fasm + its gate (shared with bitstreams/gf180)
TOOLS=$(cd "$HERE/../../common/tools" && pwd)
export HIZ_FASM=$TOOLS/hiz_fasm.py HIZ_CHECK=$TOOLS/hiz_check.py
# outputs of unused RegFiles / MULADDs registered on the routed fasm + loop gate (shared with bitstreams/gf180). Each
# package also gets loops/<header>: same routing without that patch, the board A/B (FB_PKG_<top>=<pkg>/loops)
export LOOP_FASM=$TOOLS/loop_fasm.py LOOP_CHECK=$TOOLS/loop_check.py
ICF_RTL="../../../lib/fabric_lib.sv ../psram_qspi/qspi_mem.sv ../audio_i2s/audio_i2s_core.sv icache_fb.sv seed_top.sv"

# recipe PKG: DESIGN (dir under designs/greyhound), RTL (empty = the design Makefile's), RUNS = "top:seed:header ..."
# (header = path of the pinned .h inside the package; its file name is the C symbol prefix).
recipe() {
    RTL=""
    case $1 in
    fb444d1-7ba4927c)
        DESIGN=icache_fb
        RTL="../../../lib/fabric_lib.sv ../audio_i2s/audio_i2s_core.sv icache_fb.sv fb444.sv seed_top.sv"
        RUNS="x_fb444_s1:1:icache_fb/fb444_d1.h" ;;
    p4dp-43be1852)   DESIGN=icache_fb RTL=$ICF_RTL RUNS="x_p4dp_s15:15:icache_fb/icache_fb_p4dp.h" ;;
    p8di3-2d396287)  DESIGN=icache_fb RTL=$ICF_RTL RUNS="x_p8di3_s72:72:icache_fb/icache_fb_p8di3.h" ;;
    p8di4f-5eea6dc2) DESIGN=icache_fb RTL=$ICF_RTL RUNS="x_p8di4fr_s1:1:icache_fb/icache_fb_p8di4f.h" ;;
    p8dpn-7381f79b)  DESIGN=icache_fb RTL=$ICF_RTL RUNS="x_p8dpn_s63:63:icache_fb/icache_fb_p8dpn.h" ;;
    fb444h-6b7c885)
        DESIGN=fb444h
        RUNS="fb444h_d1:6:icache_fb/fb444h_d1.h fb444h_t5:33:icache_fb/fb444h_t5.h" ;;
    vga_framebuffer_periph-bab5ed3c)
        DESIGN=vga_framebuffer_periph
        RUNS="vga_framebuffer_periph::vga_framebuffer_periph/vga_framebuffer_periph.h" ;;
    *) echo "unknown package $1" >&2; return 1 ;;
    esac
}

build_pkg() {
    local pkg=$1 w=$OUT/$1 run top seed hdr dir want got rc=0
    recipe "$pkg"
    rm -rf "$w"
    mkdir -p "$w"
    cp -r "$HERE/$pkg/rtl/." "$w/"
    for d in $FLOW_DIRS makefile.include; do ln -s "$FLOW/$d" "$w/$d"; done
    dir=$w/designs/greyhound/$DESIGN
    for run in $RUNS; do
        IFS=: read -r top seed hdr <<<"$run"
        if [ -n "$RTL" ]; then
            # the seed-sweep form the pinned bitstreams came from: NEXTPNR_FLAGS replaces the Makefile's
            make -C "$dir" TOP="$top" RTL="$RTL" \
                NEXTPNR_FLAGS="--seed $seed --pre-place $dir/icache_fb_place.py" \
                "$top.bit" "${top}_loops.bit" >"$w/$top.log" 2>&1
        else
            make -C "$dir" TOP="$top" ${seed:+SEED=$seed} "$top.bit" "${top}_loops.bit" >"$w/$top.log" 2>&1
        fi
        for v in "" loops/; do
            mkdir -p "$w/out/$v$(dirname "$hdr")"
            cp "$dir/$top${v:+_loops}.bit" "$w/out/$v${hdr%.h}.bit"
            python3 "$FLOW/scripts/bit_to_header.py" "$w/out/$v${hdr%.h}.bit" "$w/out/$v$hdr"
            want=$(awk -v f="$v$hdr" '$2 == f {print $1}' "$HERE/$pkg/SHA256SUMS")
            got=$(sha256sum "$w/out/$v$hdr" | cut -d' ' -f1)
            if [ -n "$want" ] && [ "$got" = "$want" ] && cmp -s "$w/out/$v$hdr" "$HERE/$pkg/$v$hdr"; then
                echo "$pkg $v$hdr: IDENTICAL (bit $(sha256sum "$w/out/$v${hdr%.h}.bit" | cut -c1-8))"
            else
                echo "$pkg $v$hdr: DIFFERS (got ${got:0:8}, pinned ${want:0:8}; log $w/$top.log)"
                rc=1
            fi
        done
        echo "$pkg $hdr: $(grep -h '^loop_fasm:' "$w/$top.log"), $(grep -h '^LOOP CHECK' "$w/$top.log" | cut -d: -f1)," \
            "A/B differs in $(python3 -c 'import sys; a, b = (open(f, "rb").read() for f in sys.argv[1:]); print(len(a) == len(b)
and sum(bin(x ^ y).count("1") for x, y in zip(a, b)))' "$w/out/${hdr%.h}.bit" "$w/out/loops/${hdr%.h}.bit") bits"
    done
    return $rc
}

pkgs=("$@")
[ ${#pkgs[@]} -gt 0 ] || pkgs=($(cd "$HERE" && ls -d */rtl | cut -d/ -f1))
for p in "${pkgs[@]}"; do recipe "$p"; done # reject unknown names before building

export -f build_pkg recipe
export HERE FLOW OUT FLOW_DIRS ICF_RTL TOOLS
printf '%s\n' "${pkgs[@]}" | xargs -P "${JOBS:-1}" -I{} bash -c 'build_pkg {}'
