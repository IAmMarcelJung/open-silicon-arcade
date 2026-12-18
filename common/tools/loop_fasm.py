#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""loop_fasm.py <top.fasm> <top_out.json> <bel.v3.txt>: register the outputs of every RegFile and multiplier the design
leaves free, in place in the routed fasm. Free blocks keep an all-zero config otherwise: combinational from the routing
wires to their outputs, which closes loops through the default mux inputs. On the gf180 chip these loops made used
flip-flops take wrong values. Placement and routing stay untouched."""
import json
import sys

REGISTERED = {"RegFile_32x4": ("AD_reg", "BD_reg"), "MULADD": ("ACCout",)}


def main():
    fasm, routed, bel_file = sys.argv[1:4]
    feats = {l.strip() for l in open(fasm)}
    used = {c.get("attributes", {}).get("NEXTPNR_BEL") for m in json.load(open(routed))["modules"].values()
            for c in m.get("cells", {}).values()}
    free, add = 0, []
    for f in (l.strip().split(",") for l in open(bel_file)):
        if f[0] != "BelBegin" or f[3] not in REGISTERED or f"{f[1]}/{f[2]}" in used:
            continue
        free += 1
        add += [x for x in (f"{f[1]}.{f[2]}.{p}" for p in REGISTERED[f[3]]) if x not in feats]
    if add:
        with open(fasm, "a") as f:
            f.write("".join(a + "\n" for a in add))
    print(f"loop_fasm: {free} free RegFiles / multipliers, {len(add)} outputs registered")


main()
