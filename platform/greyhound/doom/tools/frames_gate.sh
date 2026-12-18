#!/bin/bash
# frames_gate.sh [--update]: the Greyhound Doom behaviour gate (next to the byte gate ref_images.sh). Builds the
# reference images, runs each for FRAMES_MS in rvsim and compares the framebuffer hash per gametic
# (frames_cmp.py) and the frame count (= speed) with tools/ref_frames/.
# Tolerances: 0.5 % speed for the fabric/SRAM images; 4 % for the code-from-XIP flash builds (default, fbr-flash),
# where any code-size change moves the XIP cache aliasing (layout noise). fb444h (6.5 fps): frames informational
# only, the frame tagged with gametic at I_FinishUpdate is timing-sensitive there (the same image with the fabric
# store cost 3 or 5 instead of 4 cycles already differs in 23/144 and 43/122 frames).
# --update rewrites the references (only after an intended behaviour/speed change).
#   platform/greyhound/doom/tools/frames_gate.sh [--update]
cd "$(dirname "$0")/.."
UPDATE=$([ "$1" = --update ] && echo 1)
REF=tools/ref_frames
OUT=${FRAMES_OUT:-/tmp/doom_frames_gate}
FRAMES_MS=${FRAMES_MS:-300000}
TOL_STRICT=5000             # 0.5 % in frame count over FRAMES_MS
TOL_XIP=40000               # 4 %: flash-XIP layout noise
PPM=1000000
SDK=../sdk
RVSIM=$SDK/tools/rvsim/rvsim
NM=${CROSS:-riscv-none-elf-}nm
F25=25175000
F50=50350000
FR="CODE_STORE=fabric CODE_LOAD=copy FRAME_MARK=1 SOUND=1 AUDIO_NXT=1 AUDIO_OUT=i2s IRQ_VEC=sram SND_LAYOUT=c FB_RENDER=1
    FB_READS=0 PSRAM_FREAD=1 WAD_FAB=8 FB_CFG_RETRY=1 FB_CFG_HOLD_MS=0"
# rvsim models per design: fabric I$ (size,line,ways,hit,miss,code_base), clock, I2S audio (writes,clk div,tick)
I8="-I 8192,32,1,4,188,0"
I4="-I 4096,32,1,4,188,0"
A1="-a 1,1,2048"
A2="-a 1,2,2048"
mkdir -p $OUT $REF
make -s $RVSIM > /dev/null
fail=0
run() { # name speed-tolerance-ppm frames(strict|info) "rvsim opts" make target + vars...
    local n=$1 tol=$2 fmode=$3 opts=$4 t=$5; shift 5
    make -s clean > /dev/null 2>&1
    if ! make $t "$@" > $OUT/$n.build.log 2>&1; then echo "$n BUILD FAILED ($OUT/$n.build.log)"; fail=1; return; fi
    local mark=$($NM doom.elf | awk '$3 == "I_FinishUpdate" {print "0x"$1}')
    local key=$($NM doom.elf | awk '$3 == "gametic" {print "0x"$1}')
    $RVSIM $opts -t $FRAMES_MS -m $mark -K $key -H $OUT/$n.txt doom-full.bin > /dev/null 2> $OUT/$n.rvsim
    local hits=$(sed -n 's/.*marker .* hit \([0-9]*\) times.*/\1/p' $OUT/$n.rvsim)
    local spf=$(sed -n 's/.*intervals: \([0-9.]*\) s\/hit.*/\1/p' $OUT/$n.rvsim)
    local fps=$(awk -v s=$spf 'BEGIN { printf "%.2f", 1 / s }')
    if [ -n "$UPDATE" ]; then
        cp $OUT/$n.txt $REF/$n.txt
        sed -i "/^$n /d" $REF/speed.txt 2> /dev/null
        echo "$n $hits $spf" >> $REF/speed.txt
        echo "$n updated: $hits frames, $spf s/frame = $fps fps"
        return
    fi
    local rhits=$(awk -v n=$n '$1 == n {print $2}' $REF/speed.txt) rspf=$(awk -v n=$n '$1 == n {print $3}' $REF/speed.txt)
    local d=$(( (hits - rhits) * PPM / rhits )); d=${d#-}
    local fr=$(python3 $SDK/tools/rvsim/frames_cmp.py $REF/$n.txt $OUT/$n.txt 2>&1 | tail -1)
    local ok=1
    if ! python3 $SDK/tools/rvsim/frames_cmp.py $REF/$n.txt $OUT/$n.txt > /dev/null 2>&1; then
        [ $fmode = strict ] && ok=0 || fr="$fr (informational)"
    fi
    [ $d -le $tol ] || ok=0
    echo "$n $spf s/frame = $fps fps (ref $rspf), frames $hits vs $rhits ($d ppm, max $tol), $fr $([ $ok = 1 ] && echo OK || echo FAIL)"
    [ $ok = 1 ] || fail=1
}
run default       $TOL_XIP    strict "-f $F25"          doom-full.bin
run fbr-flash     $TOL_XIP    strict "-f $F25"          doom-full.bin FB_RENDER=1
run board-default $TOL_STRICT strict "$I8 -f $F25 $A1"  board-default
run p8di4f        $TOL_STRICT strict "$I8 -f $F25 $A1"  doom-full.bin $FR FABRIC_DESIGN=p8di4f
run p4dp          $TOL_STRICT strict "$I4 -f $F25 $A1"  doom-full.bin $FR FABRIC_DESIGN=p4dp
run p8dpn         $TOL_STRICT strict "$I8 -f $F25 $A1"  doom-full.bin $FR FABRIC_DESIGN=p8dpn
run d1-pal        $TOL_STRICT strict "$I8 -f $F25 $A1"  d1-image D1_PAL=pal_en
run d1-rgb332     $TOL_STRICT strict "$I8 -f $F25 $A1"  d1-image D1_PAL=none
run fb444h-d1     $TOL_STRICT info   "$I8 -f $F50 $A2"  fb444h-image
run fb444h-t5     $TOL_STRICT info   "$I8 -f $F50 $A2"  fb444h-image FB444H_TOP=fb444h_t5
make -s clean > /dev/null 2>&1
[ -n "$UPDATE" ] && exit 0
[ $fail = 0 ] && echo "all reference images: same frames, same speed" || echo "FRAMES GATE FAILED"
exit $fail
