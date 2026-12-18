#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# fetch_wl1.sh [out dir]: download the Wolfenstein 3D shareware v1.4 release (wolf3d14.zip, ECWolf's shareware
# mirror) and extract the eight *.WL1 data files (default out: platform/greyhound/wolf3d/data). The zip and every
# file are sha256-checked. Needs curl + unzip.
# The data is id Software's shareware: it stays local (*.WL1 is gitignored).
set -e
ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUT=${1:-$ROOT/platform/greyhound/wolf3d/data}
URL=https://maniacsvault.net/ecwolf/files/shareware/wolf3d14.zip
ZIP_SHA=23efc1839b9bd91de43fbd036e55aca94271293dd46d176dafd40378b2f94108
SUMS="39351624ae6f8eef4b873e060c1a6f3e5ee7e81c4939c485275a89b145336338  AUDIOHED.WL1
1e2c9ae30398a14c61a4ddd39aabaa0dbcc984cc4924a3e51df75574c259cfb9  AUDIOT.WL1
a6a6654b342f2c027bcb22bfce0a41f9fc0063b775e9e4da0c771970e53e11aa  GAMEMAPS.WL1
3458f661c9b875bca99ea22a7267771fad8f2a33c699ea732cf7c3322909bf8c  MAPHEAD.WL1
59878fec65f033b00dbb1240317d1793f5858213dc8013b4d68f9ac8b45b0c80  VGADICT.WL1
d5176f843c53415132db199c19f38591eaf3cedd35a4f7eb2698c1865d83030d  VGAGRAPH.WL1
f4cc800dc8444373092d4eaa5d6ab59d63d23a510a9d38b73ca9b3dbb700d18b  VGAHEAD.WL1
698f217257e2cbb951a4d110ba09140291f38d0121b3784d1d6be59c03a6b47b  VSWAP.WL1"

if [ -d "$OUT" ] && (cd "$OUT" && echo "$SUMS" | sha256sum -c --quiet 2> /dev/null); then
    echo "$OUT: *.WL1 already there"; exit 0
fi
command -v unzip > /dev/null || { echo "fetch_wl1.sh: needs unzip"; exit 1; }
TMP=$(mktemp -d)
trap 'rm -r "$TMP"' EXIT
curl -sSfL -o "$TMP/wolf3d14.zip" "$URL"
echo "$ZIP_SHA  $TMP/wolf3d14.zip" | sha256sum -c --quiet
unzip -q "$TMP/wolf3d14.zip" 'wolf3d14/*.WL1' -d "$TMP"
(cd "$TMP/wolf3d14" && echo "$SUMS" | sha256sum -c --quiet)
mkdir -p "$OUT"
cp "$TMP"/wolf3d14/*.WL1 "$OUT/"
echo "$OUT: Wolfenstein 3D shareware v1.4 (8 *.WL1)"
