#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""hiz_check.py <top.fasm> <top_out.json> <bel.v2.txt>: every fabric pad is either a placed design IO or has its T mux
set to VCC0 (and only to VCC0) in the fasm, i.e. its output is off. Exit 1 otherwise."""
import json
import sys

IO_TYPE = "IO_1_bidirectional_frame_config_pass"
T_SRC = "VCC0"


def main():
    fasm, routed, bel_file = sys.argv[1:4]
    feats = {l.strip() for l in open(fasm) if l.strip() and not l.startswith("#")}
    bels = [(f[1], f[2]) for f in (l.strip().split(",") for l in open(bel_file))
            if f[0] == "BelBegin" and f[3] == IO_TYPE]
    d = json.load(open(routed))
    used = {c.get("attributes", {}).get("NEXTPNR_BEL") for m in d["modules"].values()
            for c in m.get("cells", {}).values() if c["type"] == IO_TYPE}
    bad, nhiz = [], 0
    for tile, z in bels:
        if f"{tile}/{z}" in used:
            continue
        drv = sorted(f for f in feats if f.startswith(f"{tile}.") and f.endswith(f".{z}_T"))
        if drv == [f"{tile}.{T_SRC}.{z}_T"]:
            nhiz += 1
        else:
            bad.append(f"{tile}/{z}: free pad, T mux {drv or 'default (follows user logic)'}")
    if bad:
        print("HIZ CHECK FAIL:\n  " + "\n  ".join(bad))
        sys.exit(1)
    print(f"HIZ CHECK OK: {len(bels)} pads = {len(bels) - nhiz} design + {nhiz} high-Z (T = {T_SRC})")


main()
