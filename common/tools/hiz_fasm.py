#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""hiz_fasm.py <top.fasm> <top_out.json> <bel.v2.txt>: tie every fabric pad the design leaves free high-Z, in place
in the routed fasm: add <tile>.VCC0.<bel>_T (T mux = constant 1, pad output off) for each IO BEL without a placed IO
cell. Placement and routing stay untouched; only the T mux config of the free IO tiles changes. An unused FABulous IO
keeps its all-zero config otherwise: its T mux selects a routing wire that carries user logic after P&R, and the
Greyhound chip passes the fabric OE to the pad without gating."""
import json
import sys

IO_TYPE = "IO_1_bidirectional_frame_config_pass"
T_SRC = "VCC0"


def io_bels(bel_file):
    return [(f[1], f[2]) for f in (l.strip().split(",") for l in open(bel_file))
            if f[0] == "BelBegin" and f[3] == IO_TYPE]


def placed_io(routed):
    d = json.load(open(routed))
    return {c.get("attributes", {}).get("NEXTPNR_BEL") for m in d["modules"].values()
            for c in m.get("cells", {}).values() if c["type"] == IO_TYPE}


def main():
    fasm, routed, bel_file = sys.argv[1:4]
    lines = open(fasm).read().splitlines()
    feats = {l.strip() for l in lines}
    used = placed_io(routed)
    add = []
    for tile, z in io_bels(bel_file):
        if f"{tile}/{z}" in used:
            continue
        drv = [f for f in feats if f.startswith(f"{tile}.") and f.endswith(f".{z}_T")]
        want = f"{tile}.{T_SRC}.{z}_T"
        if drv and drv != [want]:
            sys.exit(f"hiz_fasm: free pad {tile}/{z} has a routed T driver {drv}")
        if want not in feats:
            add.append(want)
    if add:
        with open(fasm, "a") as f:
            f.write("".join(a + "\n" for a in add))
    print(f"hiz_fasm: {len(used)} design pads, {len(add)} free pads tied high-Z: {' '.join(add)}")


main()
