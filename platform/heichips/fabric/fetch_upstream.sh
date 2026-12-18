#!/bin/sh
# fetch_upstream.sh: clone the HeiChips 2025 sources the fabric design and RTL sims build against, at the commits
# they were verified with (not part of this repository; both Apache-2.0, FazyRV RTL MIT):
#   heichips25-tapeout/          chip top, fabric macro, FABulous tiles (m4 fabric build, m4/sim full-chip sim)
#   heichips25-fazyrv-exotiny/   FazyRV ExoTiny SoC RTL (m4/sim, m4/unit, ../doom/vsim)
# Needs git and network access; re-running checks the commits again.
set -e
cd "$(dirname "$0")"
TAPEOUT_URL=https://github.com/HeiChips/heichips25-tapeout.git
TAPEOUT_REV=000939efd136a9b56b2cfd84ae67a1d7d8b9b803
EXOTINY_URL=https://github.com/HeiChips/heichips25-fazyrv-exotiny.git
EXOTINY_REV=4c1aee8eefc89ea84d3aee82c92389309357f5e2
# submodules each build needs (the tapeout repo holds every HeiChips project)
TAPEOUT_SUBS="ip/fabulous-tiles ip/user_projects/heichips25-fazyrv-exotiny"

fetch() { # dir url rev [submodule paths]
    d=$1 url=$2 rev=$3; shift 3
    [ -d "$d/.git" ] || git clone -q "$url" "$d"
    git -C "$d" fetch -q origin "$rev" 2> /dev/null || true
    git -C "$d" -c advice.detachedHead=false checkout -q "$rev"
    git -C "$d" submodule update -q --init --recursive "$@"
    echo "$d: $(git -C "$d" rev-parse --short HEAD)"
}
fetch heichips25-tapeout "$TAPEOUT_URL" "$TAPEOUT_REV" $TAPEOUT_SUBS
fetch heichips25-fazyrv-exotiny "$EXOTINY_URL" "$EXOTINY_REV"
