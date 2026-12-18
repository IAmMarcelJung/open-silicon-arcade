#!/bin/sh
# fetch_wad.sh [out.wad]: download id Software's Doom 1.9 shareware release (doom19s.zip, idgames archive) and
# extract DOOM1.WAD (default out: platform/greyhound/doom/doom1.wad). Both files are sha256-checked. Needs curl + 7z.
# The WAD is game data under id's shareware terms: it stays local (*.wad is gitignored).
set -e
ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUT=${1:-$ROOT/platform/greyhound/doom/doom1.wad}
ZIP_SHA=cacf0142b31ca1af00796b4a0339e07992ac5f21bc3f81e7532fe1b5e1b486e6
WAD_SHA=1d7d43be501e67d927e415e0b8f3e29c3bf33075e859721816f652a526cac771
MIRRORS="https://www.gamers.org/pub/idgames/idstuff/doom/doom19s.zip
https://youfailit.net/pub/idgames/idstuff/doom/doom19s.zip"

if [ -f "$OUT" ] && echo "$WAD_SHA  $OUT" | sha256sum -c --quiet 2>/dev/null; then
    echo "$OUT: already there"; exit 0
fi
command -v 7z > /dev/null || { echo "fetch_wad.sh: needs 7z (p7zip) to unpack the LHA archive"; exit 1; }
TMP=$(mktemp -d)
trap 'rm -r "$TMP"' EXIT
for url in $MIRRORS; do
    curl -sSfL -o "$TMP/doom19s.zip" "$url" && echo "$ZIP_SHA  $TMP/doom19s.zip" | sha256sum -c --quiet && break
    echo "fetch_wad.sh: $url failed or wrong sha256"
    rm -f "$TMP/doom19s.zip"
done
[ -f "$TMP/doom19s.zip" ] || { echo "fetch_wad.sh: no mirror worked"; exit 1; }
# DOOMS_19.1 + DOOMS_19.2 = one LHA archive (DEICE.EXE does this on DOS).
7z x -y -o"$TMP/zip" "$TMP/doom19s.zip" > /dev/null
cat "$TMP/zip/DOOMS_19.1" "$TMP/zip/DOOMS_19.2" > "$TMP/dooms_19.lzh"
7z x -y -o"$TMP/lzh" "$TMP/dooms_19.lzh" DOOM1.WAD > /dev/null
echo "$WAD_SHA  $TMP/lzh/DOOM1.WAD" | sha256sum -c --quiet
mkdir -p "$(dirname "$OUT")"
cp "$TMP/lzh/DOOM1.WAD" "$OUT"
echo "$OUT: DOOM1.WAD (shareware 1.9) sha256 ${WAD_SHA%"${WAD_SHA#????????}"}"
