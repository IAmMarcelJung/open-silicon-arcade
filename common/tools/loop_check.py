#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""loop_check.py <top.fasm> <top_out.json> <bel.v3.txt> <pips.txt> <bitStreamSpec.bin>: exit 1 if the configured fabric
has a combinational loop through a block the design does not use. A mux without a routed input passes its default input
(the one with all config bits 0). Loops through used blocks only are the design's own and are just counted."""
import json
import pickle
import re
import sys
from collections import Counter, defaultdict

LUT_INPUTS = ("I0", "I1", "I2", "I3")
MUX8 = "MUX8LUT_frame_config_mux"
MULT_IN = {"A": 8, "B": 8, "C": 20}
REGFILE_ADR = 5
REGFILE_WIDTH = 4
MULT_OUT = 20


def read_bels(path):
    """(tile, bel) -> (type, {port: (tile, wire)})"""
    bels = {}
    for f in (l.strip().split(",") for l in open(path)):
        if f[0] == "BelBegin":
            cur = bels[f[1], f[2]] = (f[3], {})
        elif f[0] in ("I", "O") and len(f) == 3:
            cur[1][f[1]] = tuple(f[2].split(".", 1))
    return bels


def read_pips(path):
    """(tile, wire) -> possible sources"""
    inc = defaultdict(list)
    for l in open(path):
        f = l.split(",")
        if len(f) >= 4 and not l.startswith("#"):
            inc[f[2], f[3]].append((f[0], f[1]))
    return inc


def read_fasm(path, inc, bels):
    sel, cfg = {}, defaultdict(dict)
    for l in open(path):
        m = re.match(r"(X\d+Y\d+)\.(\w+)\.(\w+)(?:\[[\d:]+\])?\s*(?:=\s*\d*'b([01]+))?$", l.strip())
        if not m:
            continue
        tile, a, b, v = m.groups()
        if (tile, a) in bels and ((tile, b) not in inc or v):
            if v is None or "1" in v:
                cfg[tile, a][b] = v or "1"
        else:
            sel[tile, b] = a
    return sel, cfg


def mux_source(d, srcs, sel, spec):
    if len(srcs) == 1:
        return srcs[0]
    if d in sel:
        hit = [s for s in srcs if s[1] == sel[d]]
        return next((s for s in hit if s[0] == d[0]), hit[0] if hit else None)
    feats = spec.get(d[0], {})
    return next((s for s in srcs if (bits := feats.get(f"{s[1]}.{d[1]}")) is not None
                 and not any(int(v) for v in bits.values())), None)


def block_edges(ty, p, c):
    """combinational (output, inputs) pairs of a hard block"""
    if ty == MUX8:
        ins = [p[x] for x in ("A", "B", "C", "D", "E", "F", "G", "H", "S0", "S1", "S2", "S3")]
        return [(p[o], ins) for o in ("M_AB", "M_AD", "M_AH", "M_EF")]
    if ty == "RegFile_32x4":
        return [(p[f"{q}D{k}"], [p[f"{q}_ADR{j}"] for j in range(REGFILE_ADR)]) for q in "AB" if f"{q}D_reg" not in c
                for k in range(REGFILE_WIDTH)]
    if ty == "MULADD" and "ACCout" not in c:
        ins = [p[f"{q}{k}"] for q, n in MULT_IN.items() if f"{q}_reg" not in c and not (q == "C" and "ACC" in c)
               for k in range(n)]
        return [(p[f"Q{k}"], ins) for k in range(MULT_OUT)]
    return []


def lut_out(init, ins, val):
    """possible output values, and the inputs that matter, with the constant inputs folded"""
    rows = [i for i in range(16) if all(val.get(x, i >> k & 1) == (i >> k & 1) for k, x in enumerate(ins))]
    outs = {init >> i & 1 for i in rows}
    live = [x for k, x in enumerate(ins) if x not in val
            and any((init >> i & 1) != (init >> (i ^ 1 << k) & 1) for i in rows)]
    return outs, live


def build_graph(bels, inc, sel, cfg, spec, consts=None):
    """consts: dict, filled with the constant wires (wire -> 0/1)"""
    mux = {d: mux_source(d, s, sel, spec) for d, s in inc.items()}
    val = {w: int(w[1].startswith("VCC")) for d, s in inc.items() for w in [d, *s]
           if w[1].startswith(("GND", "VCC"))}
    luts, carry, pads, hard = [], [], [], []
    for key, (ty, p) in bels.items():
        c = cfg.get(key, {})
        if ty == "FABULOUS_LC":
            ins = [p[x] for x in LUT_INPUTS]
            if "IOmux" in c or "I0mux" in c:
                ins[0] = p["Ci"]
            if "FF" not in c:
                luts.append((p["O"], ins, int(c.get("INIT", "0"), 2)))
            carry.append((p["Co"], [p["Ci"], p["I1"], p["I2"]]))
        elif ty.startswith("IO_1"):
            pads.append((p["O"], p["I"], p["T"]))
        else:
            hard += block_edges(ty, p, c)
    changed = True
    while changed:                                  # constants to a fixpoint
        changed = False
        new = {d: val[s] for d, s in mux.items() if d not in val and s in val}
        for o, ins, init in luts:
            if o not in val and len(outs := lut_out(init, ins, val)[0]) == 1:
                new[o] = outs.pop()
        for o, ins in carry:                        # majority: two equal constants decide
            if o not in val:
                for v, n in Counter(val[x] for x in ins if x in val).items():
                    if n >= 2:
                        new[o] = v
        if new:
            val.update(new)
            changed = True
    if consts is not None:
        consts.update(val)
    g = defaultdict(list)
    for d, s in mux.items():
        if s and d not in val:
            g[s].append(d)
    for o, ins, init in luts:
        if o not in val:
            for x in lut_out(init, ins, val)[1]:
                g[x].append(o)
    for o, i, t in pads:
        if val.get(t) != 1:                         # output driver on: the pad reads back its own output
            g[i].append(o)
    for o, ins in carry + hard:
        if o not in val:
            for x in ins:
                if x not in val:
                    g[x].append(o)
    return g


def loops(g):
    """strongly connected components with more than one wire (iterative Tarjan)"""
    idx, low, stack, on, out = {}, {}, [], set(), []
    for root in list(g):
        if root in idx:
            continue
        work = [(root, iter(g[root]))]
        idx[root] = low[root] = len(idx)
        stack.append(root)
        on.add(root)
        while work:
            v, it = work[-1]
            for x in it:
                if x not in idx:
                    idx[x] = low[x] = len(idx)
                    stack.append(x)
                    on.add(x)
                    work.append((x, iter(g.get(x, ()))))
                    break
                if x in on:
                    low[v] = min(low[v], idx[x])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[v])
                if low[v] == idx[v]:
                    comp = []
                    while not comp or comp[-1] != v:
                        comp.append(stack.pop())
                        on.discard(comp[-1])
                    if len(comp) > 1:
                        out.append(comp)
    return out


def used_bels(routed):
    """BELs the routed design occupies (nextpnr names, MUX8 under both names)"""
    used = {c.get("attributes", {}).get("NEXTPNR_BEL") for m in json.load(open(routed))["modules"].values()
            for c in m.get("cells", {}).values()}
    return used | {b.replace("/MUX8_0", "/I") for b in used if b}         # nextpnr's name of the MUX8 bel


def owners(bels):
    """output wire -> its BEL (tile/letter)"""
    return {w: f"{t}/{z}" for (t, z), (ty, p) in bels.items() for q, w in p.items()
            if re.match(r"(O|Co|Q\d+|M_\w+|[AB]D\d)$", q)}


def main():
    fasm, routed, bel_file, pip_file, spec_file = sys.argv[1:6]
    bels, inc = read_bels(bel_file), read_pips(pip_file)
    sel, cfg = read_fasm(fasm, inc, bels)
    spec = pickle.load(open(spec_file, "rb"))["TileSpecs"]
    used, owner = used_bels(routed), owners(bels)
    found = loops(build_graph(bels, inc, sel, cfg, spec))
    bad = [sorted({owner[w] for w in c if w in owner and owner[w] not in used}) for c in found]
    bad = [b for b in bad if b]
    if bad:
        print("LOOP CHECK FAIL: combinational loops through unused blocks (run loop_fasm.py on the fasm):\n  "
              + "\n  ".join(" ".join(b) for b in bad))
        sys.exit(1)
    print(f"LOOP CHECK OK: {len(found)} combinational loops, none through an unused block")


if __name__ == "__main__":
    main()
