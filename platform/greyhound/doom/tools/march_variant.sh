#!/usr/bin/env bash
# march_variant.sh — clean build + measure one build variant into emu/variant/: rvsim s/frame, profile
# (+ top xip_miss functions), frame hashes (make frames), decoder check, ISA mix / multilib stats, images + sha256;
# PAD_SWEEP=1 adds make pad-sweep (layout-noise spread). All code in flash unless SRAM_TEXT_LD is set.
#   [PAD_SWEEP=1] [FRAMES_REF=<ref frames.txt>] tools/march_variant.sh MARCH=rv32imac_zicsr [LIB_MARCH=..] [OPT=..]
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=emu/variant
EMU_MS=${EMU_MS:-600000}
JOBS=${JOBS:-8}
CROSS=${CROSS:-riscv-none-elf-}
SRAM_TEXT_LD=${SRAM_TEXT_LD:-/dev/null}
RVSIM=../sdk/tools/rvsim/rvsim
MAP=gen/doom.map
TOP=20
# Same variables on every call: FORCE'd gen/ inputs relink when they differ.
MK=(make "$@" SRAM_TEXT_LD="$SRAM_TEXT_LD")

rm -rf "$OUT" && mkdir -p "$OUT/prof"
make clean >/dev/null
"${MK[@]}" -j"$JOBS" doom-full.bin
cp "$MAP" doom.elf doom.bin doom-full.bin "$OUT/"
(cd "$OUT" && sha256sum doom.bin doom-full.bin > sha256.txt)
"${MK[@]}" "$RVSIM"
"${MK[@]}" emu EMU_MS="$EMU_MS" EMU_DIR="$OUT/run" 2> "$OUT/rvsim.txt"
"${MK[@]}" profile EMU_DIR="$OUT/prof" 2> "$OUT/prof/rvsim.txt" > /dev/null
python3 ../sdk/tools/rvsim/profile.py "$OUT/prof/prof_raw.txt" doom.elf --nm "${CROSS}nm" --top "$TOP" \
    --cause xip_miss > "$OUT/prof/xip_miss.txt"
"${MK[@]}" frames FRAMES_MS="$EMU_MS" EMU_DIR="$OUT/frames" ${FRAMES_REF:+FRAMES_REF=$FRAMES_REF} \
    > "$OUT/frames_cmp.txt" || echo "frames: FAILED (see $OUT/frames_cmp.txt)"
"${MK[@]}" check-decode EMU_DIR="$OUT/decode" > /dev/null \
    || echo "check-decode: FAILED (see $OUT/decode/check_decode.txt)"
python3 tools/isa_stats.py doom.elf "$OUT/doom.map" "$OUT/rvsim.txt" --objdump "${CROSS}objdump" \
    --readelf "${CROSS}readelf" --label "$*" --json "$OUT/stats.json" | tee "$OUT/stats.txt"
if [ -n "${PAD_SWEEP:-}" ]; then
    "${MK[@]}" pad-sweep PAD_SWEEP_DIR="$OUT/pad" SWEEP_EMU_MS="$EMU_MS" > /dev/null
    head -2 "$OUT/pad/summary.txt"
fi
