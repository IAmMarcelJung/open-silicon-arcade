#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""worstpin_bels.py <bel.v3 in> <bel.v3 out>: pessimistic LUT-input model for nextpnr fabulous.
nextpnr 3e53a0bf times LUT inputs by the LOGICAL cell port, but routing may permute it onto any physical pin
(I0 is the slowest pin). Per FABULOUS_LC BEL, every LUT input arc to O (Delay) and its SetupHold get the worst
value over the physical pins I0..I3 of that same BEL (setup and hold both = max). Carry arcs (I1/I2/Ci -> Co,
Ci -> O) stay: carry LCs are never permuted. Prints one line per changed arc kind: old range -> new range."""
import sys
from collections import defaultdict

LC_TYPE = "FABULOUS_LC"
LUT_INS = ("I0", "I1", "I2", "I3")
LUT_OUT = "O"

src, dst = sys.argv[1], sys.argv[2]
lines = [l.rstrip("\n").split(",") for l in open(src)]

# pass 1: worst values per LC BEL
worst = {}
cur = None
for f in lines:
    if f[0] == "BelBegin":
        cur = (f[1], f[2]) if f[3] == LC_TYPE else None
        if cur:
            worst[cur] = {"delay": {}, "setup": [], "hold": []}
    elif cur and f[0] == "Delay" and f[1] in LUT_INS and f[2] == LUT_OUT:
        cond = f[4] if len(f) > 4 else ""
        worst[cur]["delay"][cond] = max(worst[cur]["delay"].get(cond, float("-inf")), float(f[3]))
    elif cur and f[0] == "SetupHold" and f[1] in LUT_INS:
        worst[cur]["setup"].append(float(f[3]))
        worst[cur]["hold"].append(float(f[4]))
    elif f[0] == "BelEnd":
        cur = None

# pass 2: rewrite
changes = defaultdict(list)     # (kind, pin) -> [(old, new)]
out, cur = [], None
for f in lines:
    if f[0] == "BelBegin":
        cur = (f[1], f[2]) if f[3] == LC_TYPE else None
    elif cur and f[0] == "Delay" and f[1] in LUT_INS and f[2] == LUT_OUT:
        new = worst[cur]["delay"][f[4] if len(f) > 4 else ""]
        changes[("delay->O", f[1])].append((float(f[3]), new))
        f = f[:3] + [f"{new:g}"] + f[4:]
    elif cur and f[0] == "SetupHold" and f[1] in LUT_INS:
        s, h = max(worst[cur]["setup"]), max(worst[cur]["hold"])
        changes[("setup", f[1])].append((float(f[3]), s))
        changes[("hold", f[1])].append((float(f[4]), h))
        f = f[:3] + [f"{s:g}", f"{h:g}"] + f[5:]
    elif f[0] == "BelEnd":
        cur = None
    out.append(",".join(f))
open(dst, "w").write("\n".join(out) + "\n")

print(f"{len(worst)} {LC_TYPE} BELs: {src} -> {dst}")
print(f"{'arc':10s} {'pin':4s} {'old min':>8s} {'old max':>8s} {'new min':>8s} {'new max':>8s} {'d min':>7s} {'d max':>7s}")
for (kind, pin), v in sorted(changes.items()):
    d = [n - o for o, n in v]
    print(f"{kind:10s} {pin:4s} {min(o for o, _ in v):8.3f} {max(o for o, _ in v):8.3f} "
          f"{min(n for _, n in v):8.3f} {max(n for _, n in v):8.3f} {min(d):+7.3f} {max(d):+7.3f}")
