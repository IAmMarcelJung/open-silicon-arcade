#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""tie_fasm.py <top.fasm> <top_out.json> <bel.v3.txt> <pips.txt> <bitStreamSpec.bin>: block every write into the
GF_SRAMs and RegFiles the design leaves free, in place in the routed fasm. Free blocks otherwise take W_en / CEN / GWEN
from their default mux inputs, and on the gf180 chip every other configuration (even an all-zero one) wrote them
(retention_test, chip 1). Free SRAM: CEN = GWEN = VCC0 (in-tile mux inputs). Free RegFile: W_en has no constant input,
so it is routed from a constant-0 wire no design net uses (constants propagated as in loop_check.py, e.g. the output of
a free LC: all-zero config = LUT INIT 0, combinational -> 0) over free wires, shortest path first (typically
X3Yn.LG_O -> E1BEG3 -> X4Yn.E1END3 -> JN2BEG0 -> W_en). Placement and design routing stay untouched; exit 1 if a free
RegFile has no such path. Gate: tie_check.py.
gf180 chip 1: does NOT keep the contents across a load of another bitstream. The writes happen during the load (the
fabric is clocked while frames arrive; GF_SRAM CEN is forced active while not configured), so gf180 build.sh runs this
only with TIE=1 (platform/gf180/retention_test/README.md)."""
import json
import pickle
import sys
from collections import deque

from loop_check import build_graph, mux_source, read_bels, read_fasm, read_pips, used_bels

SRAM, REGFILE = "GF_SRAM_512x8", "RegFile_32x4"
SRAM_OFF = ("CEN", "GWEN")      # active low: VCC0 = no access
SRAM_CONST = "VCC0"
MAX_WIRES = 40                  # path length from a constant-0 wire to W_en


def routed_wires(routed):
    """(tile, wire) of every design net (nextpnr ROUTING: wire;pip;strength triples)"""
    out = set()
    for m in json.load(open(routed))["modules"].values():
        for n in m.get("netnames", {}).values():
            r = n.get("attributes", {}).get("ROUTING", "").split(";")
            for w in r[0::3]:
                if "/" in w:
                    out.add(tuple(w.split("/", 1)))
    return out


def read_pip_names(path):
    """(src, dst) -> feature name without the tile (pips.txt column 6; the fasm prefixes the source tile)"""
    out = {}
    for l in open(path):
        f = l.strip().split(",")
        if len(f) >= 6 and not l.startswith("#"):
            out[(f[0], f[1]), (f[2], f[3])] = f[5]
    return out


def default_chains(bels, used, inc, sel, spec, wires):
    """wires whose value reaches an unrouted input pin of a used BEL over default (unselected) muxes: re-selecting one
    would change what that cell sees"""
    out = set()
    for (tile, z), (ty, p) in bels.items():
        if f"{tile}/{z}" not in used:
            continue
        for w in p.values():
            while w in inc and w not in wires and w not in sel and w not in out:
                out.add(w)
                w = mux_source(w, inc[w], sel, spec)
    return out


def zero_route(dst, inc, free, zero):
    """shortest path [src, .., dst] from a constant-0 wire to dst over free mux outputs, or None"""
    prev, q = {dst: None}, deque([(dst, 0)])
    while q:
        n, k = q.popleft()
        if k == MAX_WIRES:
            continue
        for s in inc.get(n, ()):
            if s in prev:
                continue
            prev[s] = n
            if s in zero:
                path = [s]
                while path[-1] != dst:
                    path.append(prev[path[-1]])
                return path
            if s in free:
                q.append((s, k + 1))
    return None


def main():
    fasm, routed, bel_file, pip_file, spec_file = sys.argv[1:6]
    bels, inc = read_bels(bel_file), read_pips(pip_file)
    names = read_pip_names(pip_file)
    sel, cfg = read_fasm(fasm, inc, bels)
    used, wires = used_bels(routed), routed_wires(routed)
    free_bel = {k: v for k, v in bels.items() if f"{k[0]}/{k[1]}" not in used}
    spec = pickle.load(open(spec_file, "rb"))["TileSpecs"]
    # wires a tie may re-select: not on a design net, mux not already set by the fasm, no used cell reads it
    free = {d for d in inc if d not in wires and d not in sel} - default_chains(bels, used, inc, sel, spec, wires)
    consts = {}
    build_graph(bels, inc, sel, cfg, spec, consts)
    zero = {w for w, v in consts.items() if v == 0 and w not in wires}
    add, n_sram, n_rf, fail = [], 0, 0, []
    for (tile, z), (ty, p) in sorted(free_bel.items()):
        if ty == SRAM:
            n_sram += 1
            add += [f"{tile}.{SRAM_CONST}.{p[x][1]}" for x in SRAM_OFF]
        elif ty == REGFILE:
            n_rf += 1
            path = zero_route(p["W_en"], inc, free | {p["W_en"]}, zero)
            if path is None:
                fail.append(f"{tile}/{z}")
                continue
            for s, d in zip(path, path[1:]):
                if len(inc[d]) > 1:
                    add.append(f"{s[0]}.{names[s, d]}")
                free.discard(d)
                zero.add(d)                         # later ties may branch off this one
    if fail:
        print("TIE FAIL: no free path from a constant-0 wire to W_en of " + " ".join(fail))
        sys.exit(1)
    have = {l.strip() for l in open(fasm)}
    add = [a for a in dict.fromkeys(add) if a not in have]
    if add:
        with open(fasm, "a") as f:
            f.write("".join(a + "\n" for a in add))
    print(f"tie_fasm: {n_sram} free SRAMs (CEN, GWEN = {SRAM_CONST}), {n_rf} free RegFiles (W_en = 0), "
          f"{len(add)} features added")


if __name__ == "__main__":
    main()
