#!/bin/sh
# fetch_freedoom.sh [out dir]: download the Freedoom 0.13.0 release (github.com/freedoom/freedoom, BSD 3-clause,
# see COPYING.txt in the zip) and extract freedoom1.wad + freedoom2.wad (default out: platform/greyhound/doom/).
# The zip and both WADs are sha256-checked (zip sum = the release's signed freedoom-0.13.0-CHECKSUM). Needs curl +
# unzip. The WADs stay local (*.wad is gitignored); Doom builds use them with FREEDOOM=1|2 (doom/Makefile).
set -e
ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUT=${1:-$ROOT/platform/greyhound/doom}
VER=0.13.0
URL=https://github.com/freedoom/freedoom/releases/download/v$VER/freedoom-$VER.zip
ZIP_SHA=3f9b264f3e3ce503b4fb7f6bdcb1f419d93c7b546f4df3e874dd878db9688f59
WAD1_SHA=7323bcc168c5a45ff10749b339960e98314740a734c30d4b9f3337001f9e703d
WAD2_SHA=a8772e088847032510d97ba2312406a6998f21cbab44d4ff10696faa9c0ecd4b

have() { [ -f "$OUT/$1" ] && echo "$2  $OUT/$1" | sha256sum -c --quiet 2> /dev/null; }
if have freedoom1.wad $WAD1_SHA && have freedoom2.wad $WAD2_SHA; then
    echo "$OUT: freedoom1.wad + freedoom2.wad $VER already there"; exit 0
fi
TMP=$(mktemp -d)
trap 'rm -r "$TMP"' EXIT
curl -sSfL -o "$TMP/fd.zip" "$URL"
echo "$ZIP_SHA  $TMP/fd.zip" | sha256sum -c --quiet
unzip -q "$TMP/fd.zip" "freedoom-$VER/freedoom1.wad" "freedoom-$VER/freedoom2.wad" "freedoom-$VER/COPYING.txt" \
    -d "$TMP"
echo "$WAD1_SHA  $TMP/freedoom-$VER/freedoom1.wad" | sha256sum -c --quiet
echo "$WAD2_SHA  $TMP/freedoom-$VER/freedoom2.wad" | sha256sum -c --quiet
mkdir -p "$OUT"
cp "$TMP/freedoom-$VER/freedoom1.wad" "$TMP/freedoom-$VER/freedoom2.wad" "$OUT/"
echo "$OUT: freedoom1.wad + freedoom2.wad (Freedoom $VER, BSD 3-clause)"
