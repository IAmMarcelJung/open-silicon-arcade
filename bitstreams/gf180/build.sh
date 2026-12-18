#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# build.sh [PKG...]: rebuild the pinned gf180 bitstreams from their RTL and check them against SHA256SUMS.
# Run inside `nix develop .#gf180` (yosys 0.68, nextpnr-generic 3e53a0bf, python3 + fasm). Flow files: fabric/.
# No PKG = all. Work dirs: build/<pkg>/ (gitignored); OUT=<dir> to build elsewhere, JOBS=<n> packages in parallel.
#
# Flow: yosys synth_fabulous with the gf180 bring-up techmaps (optionally split around an ABC
# script), optional BEL pins (common/tools/bel_pin.py), nextpnr-generic --uarch fabulous with the tt3v30 timing model
# (fabric/fabulous; TM=wpclk: worst LUT pin + ripple clock map, built in the work dir), the MUX8 feature rename,
# unused pads high-Z on the routed fasm (common/tools/hiz_fasm.py) + gate (hiz_check.py), outputs of unused RegFiles and
# multipliers registered (loop_fasm.py: no combinational loops through them) + gate (loop_check.py), bit_gen.py.
# TIE=1 only: write enables of unused GF_SRAMs / RegFiles tied off (tie_fasm.py) + gate (tie_check.py); not the default:
# on chip 1 the loads still write into them (retention_test/README.md).
# Oscillation test only (osc-*): probe taps on those loops (osc_test/tools/osc_fasm.py), loops kept, gate bypassed.
# RTL is copied into the work dir and read with relative paths (yosys puts source paths into net names).
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
FLOW=${GF180_FLOW:-$HERE/fabric}
TOOLS=$ROOT/common/tools
OUT=${OUT:-$HERE/build}
RF=$ROOT/platform/gf180/rf_test
PR=$ROOT/platform/gf180/pr_test
FLASH=$ROOT/platform/gf180/flash
LCD=$ROOT/platform/gf180/lcd_test
LCDR=$ROOT/platform/gf180/lcd_rtl
OSC=$ROOT/platform/gf180/osc_test
BOUNCE=$ROOT/platform/gf180/bounce
SKEW=$ROOT/platform/gf180/skew_test
SKEW2=$ROOT/platform/gf180/skew2_test
CLK_MAP=clk_stitch_tt3v30.json   # fabric/timing: clock arrival per tile (TM=wpclk)
LSW=$ROOT/platform/gf180/loopsw_test
RET=$ROOT/platform/gf180/retention_test

# recipe PKG: SRC (dir of the RTL), RTL (files, read in this order), EXT (RTL files from elsewhere, read after RTL), TOP, PARAMS (chparam args), SYNTH_EXTRA,
# ABC (script name in fabric/abc, empty = synth_fabulous' own mapping), PCF, SEED, BIT (pinned file in the package),
# POST (function run in the work dir after bit_gen, makes the package's other files), PROBE (osc_fasm.py taps + kicks),
# LOOP (keep = no loop_fasm, loop_check must fail: the oscillation test only). design_loops.fasm = routed fasm before
# loop_fasm (for A/B bitstreams with the loops kept, same routing); PNR_ARGS (extra nextpnr arguments), PATCH
# (function run on the routed fasm after the high-Z step, before the loop gate), TIE (1 = tie_fasm.py after the loop
# gate; design_untied.fasm = the fasm before it)
# TM (placer timing model: empty = fabric/fabulous tt3v30; wpclk = worstpin_bels.py + clk_bels.py with
# fabric/timing/$CLK_MAP: the placer sees the worst LUT pin and the ripple clock; wpclks = wpclk + SRAM input setup
# arcs (sram_bels.py, sign-off margin SRAM_DERATE: empty = the tool's default) and a CLK port on the SRAM cells
# (sram_clk.py)), PIN (<net>@<bel> ...: bel_pin.py)
recipe() {
    SRC="" PARAMS="" SYNTH_EXTRA="" ABC="" RTL="" EXT="" POST="" PROBE="" LOOP="" TM="" PIN="" PNR_ARGS="" PATCH="" TIE=""
    SRAM_DERATE=""
    LSW_ARGS=""
    case $1 in
    doom_dec-1dee29ee)   # I$ decode-cycle RTL, SRAM-aware placement; qspi_sck (= sequencer ph)
        # FF pinned: balances QSPI out vs in paths
        doom_recipe "$1"; SEED=20 TM=wpclks PIN=soc.qspi_sck@X1Y8/F SRAM_DERATE=1 ;;   # placed with no extra SRAM setup
    rf_a0b0-*) rf_recipe 0 0 0 4 rf_a0b0.bit ;;
    rf_a1b1-*) rf_recipe 1 1 0 3 rf_a1b1.bit ;;
    rf_dump-*) rf_recipe 0 0 1 3 rf_dump.bit ;;
    pr_a-*) pr_recipe 0 pr_a.bit ;;
    pr_b-*) pr_recipe 1 pr_b.bit; POST=pr_packets ;;
    flash_loader_dec-*)   # RP2040 <-> flash / PSRAM of the decoder Pmod (74AHC138 not fitted, CS bridged)
        SRC=$FLASH/rtl TOP=flash_loader_dec_top RTL="flash_loader_dec_top.sv flash_loader_top.sv"
        PCF=$FLASH/syn/flash_loader_dec.pcf SEED=1 BIT=flash_loader_dec.bit ;;
    lcd_test-*)
        SRC=$LCD/rtl TOP=lcd_test_top RTL=lcd_test_top.sv PCF=$LCD/syn/lcd_test.pcf SEED=1 BIT=lcd_test.bit ;;
    lcd_rtl-*)   # Doom's gf_periph from its package
        SRC=$LCDR/rtl TOP=lcd_rtl_top RTL="lcd_rtl_top.sv lcd_rtl_seq.sv" EXT=$HERE/doom_dec-1dee29ee/rtl/gf_periph.sv
        PCF=$LCDR/syn/lcd_rtl.pcf SEED=6 BIT=lcd_rtl.bit ;;
    osc-*)
        SRC=$OSC/rtl TOP=osc_test_top RTL="osc_test_top.sv osc_test.sv" PCF=$OSC/syn/osc_test.pcf SEED=1 BIT=osc.bit
        # taps: most active loop outputs (model); kicks: first free port of each list (osc_fasm.py)
        M="C3|C6|C16|B0|B4|A1|A5|C13|C2|B2|A2"   # MULADD ports, constant in earlier builds first
        PROBE="osc_probe_mul=X6Y12.Q7+Q6+Q5 osc_probe_rf=X4Y12.BD3+BD1+BD0 osc_kick_m0@X6Y12.$M osc_kick_m1@X6Y12.$M
 osc_kick_m2@X6Y12.$M osc_kick_m3@X6Y12.$M osc_kick_m4@X6Y12.$M osc_kick_r0@X4Y12.W_en
 osc_kick_r1@X4Y12.D0|D1|D2|D3 osc_kick_r2@X4Y12.D1|D2|D3|D0 osc_kick_r3@X4Y12.B_ADR2|A_ADR3|W_ADR0|W_ADR1"
        LOOP=keep POST=osc_quiet ;;
    bounce-*)    # upstream st7735_bounce unchanged (its own Global_Clock / WARMBOOT / sw0 reset); only the pins differ
        SRC=$BOUNCE/rtl TOP=st7735_bounce RTL="st7735_bounce.v st7735_controller.v video_generator_bounce.v"
        PCF=$BOUNCE/syn/bounce.pcf SEED=10 BIT=bounce.bit POST=bounce_loops ;;
    skew-*)      # clock-skew probe: pinned probe columns (rtl/skew_probe.sv = syn/gen_probe.py output)
        SRC=$SKEW/rtl TOP=skew_test_top RTL="skew_test_top.sv skew_ctrl.sv skew_probe.sv" PCF=$SKEW/syn/skew_test.pcf
        SEED=1 BIT=skew.bit POST=skew_post ;;
    loopsw-*)    # loop switch: RegFile X4Y12 used, its port B left on the default loop muxes; probe taps patched in
        loopsw_recipe loopsw_test; SEED=14 BIT=loopsw.bit ;;
    loopsw_scope-*)      # loopsw + probe copies on Pmod J5 (Bank1) fpga[27] / fpga[25] for a scope
        loopsw_recipe loopsw_scope; PARAMS="-set SCOPE 1" SEED=11 BIT=loopsw_scope.bit ;;
    loopsw_scope_reg-*)  # loopsw_scope with port B read registered (BD_reg): the loop steps once per clk
        loopsw_recipe loopsw_scope; PARAMS="-set SCOPE 1 -set BD_REG 1" SEED=11 BIT=loopsw_scope_reg.bit LSW_ARGS=--reg ;;
    skew2-*)     # clock-skew probe v2: activity modes, pad length 0..3, rings (rtl/skew2_probe.sv + skew2_modes.sv generated)
        skew2_recipe skew2; SEED=5 BIT=skew2.bit POST=skew2_post ;;
    skew2b-*)    # v2b (SKEW2_VARIANT=v2b): ring L at the top of X2, twin modes aL0n / aL3n (rtl/skew2b_*.sv generated)
        skew2_recipe skew2b; SEED=2 BIT=skew2b.bit POST=skew2b_post ;;
    retention-*) # RegFile / SRAM retention across reconfiguration; POST: blank.bit (empty config, pads high-Z)
        SRC=$RET/rtl TOP=retention_top RTL="retention_top.sv retention.sv" PCF=$RET/syn/retention.pcf SEED=1
        BIT=retention.bit POST=retention_post ;;
    tieoff-*)    # board check of tie_fasm.py: lcd_test with the ties (same routing as the pinned lcd_test); POST: blank_tied.bit
        SRC=$LCD/rtl TOP=lcd_test_top RTL=lcd_test_top.sv PCF=$LCD/syn/lcd_test.pcf SEED=1 BIT=lcd_test_tied.bit
        POST=tieoff_post TIE=1 ;;
    doom_dec_tied-*)   # doom_dec-1dee29ee + ties (no run-time writes into free blocks); POST: untied = pinned doom_dec.bit
        recipe doom_dec-1dee29ee; BIT=doom_dec_tied.bit POST=doom_tied_post TIE=1 ;;
    *) echo "unknown package $1" >&2; return 1 ;;
    esac
}
doom_recipe() {  # PKG
    SRC=$HERE/$1/rtl TOP=nb_gf_top SYNTH_EXTRA=-nofsm ABC=area PCF=$HERE/$1/pins.pcf BIT=doom_dec.bit
    RTL="nb_gf_top.sv nb_gf_soc.sv nb_core.sv nb_icache.sv nib_muladd_mux.sv nb_seq.sv gf_periph.sv"
}

loopsw_recipe() {   # PCF name; loop nets locked to the blank fabric's default paths; nextpnr's STA cannot time through the loop
    SRC=$LSW/rtl TOP=loopsw_top RTL="loopsw_top.sv loopsw_ctrl.sv loopsw_ruler.sv" PCF=$LSW/syn/$1.pcf
    PNR_ARGS="--pre-route $LSW/syn/lock_route.py --ignore-loops" PATCH=loopsw_patch POST=loopsw_post
}

skew2_recipe() {   # GEN (prefix of the generated rtl/<GEN>_modes.sv + <GEN>_probe.sv)
    SRC=$SKEW2/rtl TOP=skew2_test_top RTL="skew2_test_top.sv skew2_ctrl.sv $1_modes.sv $1_probe.sv"
    PCF=$SKEW/syn/skew_test.pcf
    SYNTH_EXTRA="-nofsm -nordff"   # mode decode stays logic after the mode register (no ROM read register)
    PNR_ARGS=--ignore-loops        # the two enable-gated ring oscillators
}

rf_recipe() {   # AREG BREG DUMP SEED BIT
    SRC=$RF/rtl TOP=rf_test_top RTL="rf_test_top.sv rf_test.sv" PCF=$RF/syn/rf_test.pcf
    PARAMS="-set AREG $1 -set BREG $2 -set DUMP $3" SEED=$4 BIT=$5
}

pr_recipe() {   # VARIANT BIT; A and B share netlist, seed and pins: only the 8 LUT INITs differ
    SRC=$PR/rtl TOP=pr_test_top RTL="pr_test_top.sv pr_test.sv" PCF=$RF/syn/rf_test.pcf
    PARAMS="-set VARIANT $1" SEED=1 BIT=$2
}

osc_quiet() {    # control: osc's routed fasm + the unused-block outputs registered (loop_fasm), nothing else
    local bel=$FLOW/fabulous/.FABulous/bel.v3.txt spec=$FLOW/fabulous/bitStreamSpec.bin
    cp design.fasm quiet.fasm && : > bitcheck.log &&
    python3 "$TOOLS/loop_fasm.py" quiet.fasm design_out.json "$bel" &&
    python3 "$TOOLS/loop_check.py" quiet.fasm design_out.json "$bel" "$FLOW/fabulous/.FABulous/pips.txt" "$spec" &&
    echo "osc_quiet: $(diff design.fasm quiet.fasm | grep -c '^>') features added, $(diff design.fasm quiet.fasm |
        grep -c '^<') removed" &&
    python3 "$FLOW/scripts/bit_gen.py" -genBitstream quiet.fasm "$spec" osc_quiet.bit > bitgen_quiet.log 2>&1 &&
    for b in "osc.bit loops" "osc_quiet.bit noloops"; do    # probes, kicks and loops decoded from the bits
        set -- $b
        python3 "$OSC/tools/bit_check.py" "$1" design_out.json "$bel" "$FLOW/fabulous/.FABulous/pips.txt" "$spec" "$2" \
            $PROBE >> bitcheck.log 2>&1 || return 1
    done && grep "^BIT CHECK" bitcheck.log
}

loopsw_patch() {  # loop check + probe taps (loopsw_test/tools/loopsw_fasm.py), model delays -> loop.json
    python3 "$LSW/tools/loopsw_fasm.py" design.fasm design_out.json "$FLOW/fabulous/.FABulous/bel.v3.txt" \
        "$FLOW/fabulous/.FABulous/pips.txt" "$FLOW/fabulous/bitStreamSpec.bin" --json loop.json $LSW_ARGS
}

loopsw_post() {   # final fasm re-checked (loop + probes); model: ruler taps + control Fmax, loop rates per content set
    python3 "$LSW/tools/loopsw_fasm.py" design.fasm design_out.json "$FLOW/fabulous/.FABulous/bel.v3.txt" \
        "$FLOW/fabulous/.FABulous/pips.txt" "$FLOW/fabulous/bitStreamSpec.bin" --check $LSW_ARGS > check.log &&
    python3 "$LSW/tools/loopsw_model.py" design_out.json "$FLOW/fabulous/.FABulous" "$SKEW/tools/clk_tt3v30.json" \
        --json predict.json > predict.txt &&
    python3 "$LSW/tools/loopsw_predict.py" loop.json --merge predict.json $LSW_ARGS >> predict.txt
}

bounce_loops() {  # A/B: same routing, unused-block outputs NOT registered (loops kept); loop_check must fail on it
    local bel=$FLOW/fabulous/.FABulous/bel.v3.txt spec=$FLOW/fabulous/bitStreamSpec.bin
    ! python3 "$TOOLS/loop_check.py" design_loops.fasm design_out.json "$bel" "$FLOW/fabulous/.FABulous/pips.txt" "$spec" \
        > loops_ab.log 2>&1 &&
    echo "bounce_loops: $(diff design_loops.fasm design.fasm | grep -c '^>') loop-fix features left out" &&
    python3 "$FLOW/scripts/bit_gen.py" -genBitstream design_loops.fasm "$spec" bounce_loops.bit > bitgen_loops.log 2>&1
}

PR_SUBSET_COL=3     # pr_c3_b.bin: only this column's frames
pr_packets() {      # partial packets between the pinned pr_a.bit and this pr_b.bit; LUT column map = pr_decode.py
    local a=("$HERE"/pr_a-*/pr_a.bit) t=$PR/tools/bit_partial.py
    [ ${#a[@]} -eq 1 ] && [ -f "${a[0]}" ] || { echo "need exactly one pinned pr_a-*/pr_a.bit" >&2; return 1; }
    python3 "$t" diff "${a[0]}" design.bit pr_a2b.bin &&
    python3 "$t" diff design.bit "${a[0]}" pr_b2a.bin &&
    python3 "$t" diff "${a[0]}" design.bit pr_c3_b.bin --cols $PR_SUBSET_COL &&
    python3 "$t" empty pr_empty.bin &&
    python3 "$PR/sim/lut_map.py" design_out.json
}

skew_post() {    # model prediction per tap (ideal clock, clock ripple k = 0.3, 1): table + JSON for tools/skew_read.py
    python3 "$SKEW/tools/skew_model.py" design_out.json "$FLOW/fabulous/.FABulous" "$SKEW/tools/clk_tt3v30.json" \
        --json predict.json > predict.txt
}

skew2_post() {   # model per tap / pad length, rings, other paths: table + JSON for tools/skew2_read.py
    python3 "$SKEW2/tools/skew2_model.py" design_out.json "$FLOW/fabulous/.FABulous" "$SKEW/tools/clk_tt3v30.json" \
        --json predict.json > predict.txt
}

skew2b_post() {
    SKEW2_VARIANT=v2b skew2_post
}

retention_post() {   # blank.bit: no design, every pad T = VCC0 (hiz_fasm.py on an empty fasm), all else config 0
    local bel=$FLOW/fabulous/.FABulous/bel.v3.txt
    echo '{"modules": {}}' > blank_out.json && : > blank.fasm &&
    python3 "$TOOLS/hiz_fasm.py" blank.fasm blank_out.json "$bel" > blank.log &&
    python3 "$TOOLS/hiz_check.py" blank.fasm blank_out.json "$bel" >> blank.log &&
    python3 "$FLOW/scripts/bit_gen.py" -genBitstream blank.fasm "$FLOW/fabulous/bitStreamSpec.bin" blank.bit \
        > bitgen_blank.log 2>&1 && tail -1 blank.log
}

tieoff_post() {   # untied lcd_test = the pinned one; blank_tied.bit = retention's blank.bit + ties (the A/B pair)
    local bel=$FLOW/fabulous/.FABulous/bel.v3.txt spec=$FLOW/fabulous/bitStreamSpec.bin
    local pips=$FLOW/fabulous/.FABulous/pips.txt
    python3 "$FLOW/scripts/bit_gen.py" -genBitstream design_untied.fasm "$spec" lcd_test_untied.bit > bitgen_untied.log 2>&1 &&
    cmp lcd_test_untied.bit "$HERE/lcd_test-68c488a2/lcd_test.bit" &&
    echo '{"modules": {}}' > blank_out.json && : > blank.fasm &&
    python3 "$TOOLS/hiz_fasm.py" blank.fasm blank_out.json "$bel" > blank.log &&
    python3 "$FLOW/scripts/bit_gen.py" -genBitstream blank.fasm "$spec" blank.bit > bitgen_blank.log 2>&1 &&
    cmp blank.bit "$HERE/retention-833074c9/blank.bit" &&
    cp blank.fasm blank_tied.fasm &&
    python3 "$TOOLS/tie_fasm.py" blank_tied.fasm blank_out.json "$bel" "$pips" "$spec" >> blank.log &&
    python3 "$TOOLS/tie_check.py" blank_tied.fasm blank_out.json "$bel" "$pips" "$spec" blank.fasm >> blank.log &&
    python3 "$FLOW/scripts/bit_gen.py" -genBitstream blank_tied.fasm "$spec" blank_tied.bit > bitgen_blank_tied.log 2>&1 &&
    echo "tieoff_post: untied lcd_test = pinned lcd_test.bit, untied blank = pinned blank.bit; $(tail -1 blank.log)"
}

doom_tied_post() {   # the fasm before tie_fasm builds the pinned doom_dec.bit: same placement and design routing
    python3 "$FLOW/scripts/bit_gen.py" -genBitstream design_untied.fasm "$FLOW/fabulous/bitStreamSpec.bin" \
        doom_dec_untied.bit > bitgen_untied.log 2>&1 &&
    cmp doom_dec_untied.bit "$HERE/doom_dec-1dee29ee/doom_dec.bit" &&
    echo "doom_tied_post: untied doom_dec = pinned doom_dec.bit"
}

synth_script() {
    local maps="-cells-map $FLOW/techmap/cells_map.v -arith-map $FLOW/techmap/arith_map.v \
 -extra-plib $FLOW/primitives/prims.v -extra-plib $FLOW/primitives/extra_primitives.v \
 -extra-map $FLOW/techmap/ff_map.v -extra-map $FLOW/techmap/io_map.v -extra-map $FLOW/techmap/latches_map.v \
 -extra-map $FLOW/techmap/regfile_map.v -extra-mlibmap $FLOW/memlib/ram_regfile.txt"
    local sf="synth_fabulous -top $TOP $SYNTH_EXTRA -lut 4 -carry ha \
 -ff \$_DFF_P_ x -ff \$_DFFE_PP_ x -ff \$_SDFF_PP?_ x -ff \$_SDFFCE_PP?P_ x -ff \$_DLATCH_?_ x $maps"
    echo "read_verilog -sv -DSYNTH $(for f in $RTL $EXT; do printf 'rtl/%s ' "$(basename "$f")"; done)"
    [ -z "$PARAMS" ] || echo "chparam $PARAMS $TOP"
    echo "hierarchy -top $TOP"
    echo "proc"
    echo "setattr -unset init"
    if [ -n "$ABC" ]; then
        echo "delete t:\$meminit t:\$meminit_v2"
        echo "$sf -run :map_luts"
        echo "abc -lut 4 -dress -script $FLOW/abc/$ABC.abc"
        echo "clean"
        echo "$sf -run map_cells:"
    else
        echo "$sf"
    fi
    echo "tee -o stat.txt stat"
    echo "write_json -noscopeinfo design.json"
}

loop_gate() {   # in the work dir; uses build_pkg's $bel
    local chk=(python3 "$TOOLS/loop_check.py" design.fasm design_out.json "$bel" "$FLOW/fabulous/.FABulous/pips.txt"
               "$FLOW/fabulous/bitStreamSpec.bin")
    if [ "$LOOP" = keep ]; then     # gate bypassed on purpose: the oscillation test keeps the loops
        ! "${chk[@]}" > loop.log && echo "LOOP CHECK BYPASSED: loops through unused blocks kept on purpose" >> loop.log
    else
        cp design.fasm design_loops.fasm
        python3 "$TOOLS/loop_fasm.py" design.fasm design_out.json "$bel" > loop.log && "${chk[@]}" >> loop.log
    fi
}

tie_gate() {    # in the work dir; uses build_pkg's $bel
    cp design.fasm design_untied.fasm
    if [ -z "$TIE" ]; then echo "tie_fasm not run (TIE unset)" > tie.log; return; fi
    local a=(design.fasm design_out.json "$bel" "$FLOW/fabulous/.FABulous/pips.txt" "$FLOW/fabulous/bitStreamSpec.bin")
    python3 "$TOOLS/tie_fasm.py" "${a[@]}" > tie.log && python3 "$TOOLS/tie_check.py" "${a[@]}" design_untied.fasm >> tie.log
}

build_pkg() {
    local pkg=$1 w=$OUT/$1 bel want got
    recipe "$pkg"
    rm -rf "$w"
    mkdir -p "$w/rtl"
    for f in $RTL; do cp "$SRC/$f" "$w/rtl/"; done
    for f in $EXT; do cp "$f" "$w/rtl/"; done
    cd "$w"
    synth_script > synth.ys
    bel=$FLOW/fabulous/.FABulous/bel.v3.txt
    local fab=$FLOW/fabulous
    case $TM in wpclk) fab=$w/fab_wpclk ;; wpclks) fab=$w/fab_wpclks ;; esac
    if ! { yosys -q -l synth.log -s synth.ys &&
           { [ -z "$PIN" ] || python3 "$TOOLS/bel_pin.py" design.json $PIN > pin.log; } &&
           { [ -z "$TM" ] || { python3 "$TOOLS/worstpin_bels.py" "$bel" bel_wp.txt > tm.log &&
               python3 "$TOOLS/clk_bels.py" "$FLOW/fabulous" "$FLOW/timing/$CLK_MAP" "$w/fab_wpclk" --bel bel_wp.txt >> tm.log; }; } &&
           { [ "$TM" != wpclks ] || { python3 "$TOOLS/sram_bels.py" "$w/fab_wpclk" "$FLOW/timing/$CLK_MAP" "$fab" \
                 ${SRAM_DERATE:+--derate "$SRAM_DERATE"} >> tm.log &&
               python3 "$TOOLS/sram_clk.py" design.json >> tm.log; }; } &&
           FAB_ROOT=$fab nextpnr-generic --uarch fabulous --seed "$SEED" --json design.json \
             --write design_out.json -o fasm=design.fasm -o pcf="$PCF" --log pnr.log --timing-allow-fail \
             --placer-heap-cell-placement-timeout 0 $PNR_ARGS > /dev/null 2>&1 &&
           sed -i -E 's/\.MUX8_0\.I\./.I./' design.fasm &&
           python3 "$TOOLS/hiz_fasm.py" design.fasm design_out.json "$bel" > hiz.log &&
           python3 "$TOOLS/hiz_check.py" design.fasm design_out.json "$bel" >> hiz.log &&
           { [ -z "$PROBE" ] || python3 "$OSC/tools/osc_fasm.py" design.fasm design_out.json "$bel" \
               "$FLOW/fabulous/.FABulous/pips.txt" "$FLOW/fabulous/bitStreamSpec.bin" $PROBE > probe.log 2>&1; } &&
           { [ -z "$PATCH" ] || $PATCH > patch.log 2>&1; } &&
           loop_gate && tie_gate &&
           python3 "$FLOW/scripts/bit_gen.py" -genBitstream design.fasm "$FLOW/fabulous/bitStreamSpec.bin" \
             design.bit > bitgen.log 2>&1; }; then
        echo "$pkg: BUILD FAILED (logs in $w)"; return 1
    fi
    cp design.bit "$BIT"
    [ -z "$POST" ] || $POST > post.log 2>&1 || { echo "$pkg: POST FAILED (logs in $w)"; return 1; }
    # every file in SHA256SUMS: built = pinned
    local f bad=""
    while read -r want f; do
        got=$(sha256sum "$f" 2>/dev/null | cut -d' ' -f1)
        if [ "$got" != "$want" ] || ! cmp -s "$f" "$HERE/$pkg/$f"; then bad+=" $f(got ${got:0:8}, pinned ${want:0:8})"; fi
    done < "$HERE/$pkg/SHA256SUMS"
    got=$(sha256sum design.bit | cut -d' ' -f1)
    if [ -z "$bad" ] && grep -q " $BIT\$" "$HERE/$pkg/SHA256SUMS"; then
        echo "$pkg $BIT: IDENTICAL (sha256 ${got:0:8}, $(tail -1 hiz.log), $(tail -1 loop.log), $(tail -1 tie.log))"
    else
        echo "$pkg $BIT: DIFFERS:${bad:- $BIT not pinned} (logs in $w)"; return 1
    fi
}

pkgs=("$@")
[ ${#pkgs[@]} -gt 0 ] || pkgs=($(cd "$HERE" && ls -d */SHA256SUMS | cut -d/ -f1))
for p in "${pkgs[@]}"; do recipe "$p"; done # reject unknown names before building

export -f build_pkg recipe doom_recipe rf_recipe loopsw_recipe pr_recipe pr_packets osc_quiet bounce_loops skew_post skew2_post skew2b_post skew2_recipe loop_gate \
    synth_script loopsw_patch loopsw_post retention_post tie_gate tieoff_post doom_tied_post
export HERE ROOT FLOW TOOLS OUT CLK_MAP RF PR PR_SUBSET_COL FLASH LCD LCDR OSC BOUNCE SKEW SKEW2 LSW RET
printf '%s\n' "${pkgs[@]}" | xargs -P "${JOBS:-1}" -I{} bash -c 'build_pkg {}'
