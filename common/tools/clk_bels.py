#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""clk_bels.py <fab_root in> <clk map json> <fab_root out> [--bel <bel.v3.txt>]: a FABulous nextpnr timing root whose
BEL timing carries the fabric's ripple clock, so the PLACER sees the skew. The map gives the clock arrival per tile (ns).
Per BEL in tile t: ClkToOut += clk(t), setup += C - clk(t), C = max clock arrival of the map (no setup gets smaller;
every FF -> FF path gets + C, so nextpnr's period - C = the period with the ripple clock). Hold untouched.
--bel: start from this bel.v3.txt instead of the root's own (e.g. worstpin_bels.py output). The root's other files are
symlinked into the new root."""
import argparse
import json
from pathlib import Path

BEL = Path(".FABulous/bel.v3.txt")

ap = argparse.ArgumentParser()
ap.add_argument("src", type=Path)
ap.add_argument("clk_map", type=Path)
ap.add_argument("dst", type=Path)
ap.add_argument("--bel", type=Path, help="bel.v3.txt to start from (default: <src>/.FABulous/bel.v3.txt)")
a = ap.parse_args()

clk = json.load(open(a.clk_map))
C = max(clk.values())
for p in a.src.rglob("*"):
    rel = p.relative_to(a.src)
    if p.is_dir() or rel == BEL:
        continue
    q = a.dst / rel
    q.parent.mkdir(parents=True, exist_ok=True)
    if not q.exists():
        q.symlink_to(p.resolve())
out, tile, n_c2q, n_su = [], None, 0, 0
for line in open(a.bel or a.src / BEL):
    f = line.rstrip("\n").split(",")
    if f[0] == "BelBegin":
        tile = f[1]
    c = clk.get(tile, 0.0)
    if f[0] == "ClkToOut":
        f[3] = f"{float(f[3]) + c:.3f}"
        n_c2q += 1
    elif f[0] == "SetupHold":
        f[3] = f"{float(f[3]) + C - c:.3f}"
        n_su += 1
    out.append(",".join(f))
(a.dst / BEL).parent.mkdir(parents=True, exist_ok=True)
(a.dst / BEL).write_text("\n".join(out) + "\n")
print(f"{a.dst / BEL}: {n_c2q} ClkToOut + clk(tile), {n_su} SetupHold + {C:.3f} - clk(tile); period offset C = {C:.3f} ns")
