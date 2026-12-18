#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""report.py <fasm> <routed json> <pnr.log>: utilisation + crit, RegFile BELs vs the pinned plan, W_en pips."""
import json
import re
import sys

N_TILES = 12
TILE_Y0 = 1
fasm, routed, log = sys.argv[1:4]
txt = open(log).read()
m = re.search(r"Device utilisation:(.*?)\n\n", txt, re.S)
print(m.group(1).rstrip() if m else "no utilisation")
crit = re.findall(r"Max frequency for clock.*", txt)
print(crit[-1] if crit else "no crit line")
d = json.load(open(routed))
bels = {}
for mod in d["modules"].values():
    for cn, c in mod.get("cells", {}).items():
        if c["type"] == "RegFile_32x4":
            bels[cn] = c.get("attributes", {}).get("NEXTPNR_BEL", "?")
ok = True
for t in range(N_TILES):
    name = next((n for n in bels if n.endswith(f"rf{t}")), None)
    want = f"X4Y{t + TILE_Y0}/A"
    got = bels.get(name, "missing")
    ok &= got == want
    print(f"rf{t:<2} -> {got} (want {want})")
print("REGFILE PINNING", "OK" if ok else "MISMATCH")
for line in open(fasm):
    if re.match(r"X4Y\d+\.\w+\.W_en$", line.strip()):
        print("W_en pip:", line.strip())
