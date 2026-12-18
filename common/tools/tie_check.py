#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""tie_check.py <top.fasm> <top_out.json> <bel.v3.txt> <pips.txt> <bitStreamSpec.bin> [<fasm before tie_fasm>]: exit 1
unless every GF_SRAM the design leaves free has CEN = GWEN = 1 and every free RegFile W_en = 0 in the configured fabric
(constants propagated as in loop_check.py: unrouted muxes pass their default input, an all-zero LC outputs 0), and no
pip feature drives a wire of a design net from anything but its routed source (tie_fasm.py must not re-select a mux of
the design). With the fasm before tie_fasm.py: that fasm is kept whole, and no added feature drives a wire a used cell
reads over default muxes."""
import json
import pickle
import re
import sys

from loop_check import build_graph, read_bels, read_fasm, read_pips, used_bels
from tie_fasm import default_chains, routed_wires

WANT = {"GF_SRAM_512x8": {"CEN": 1, "GWEN": 1}, "RegFile_32x4": {"W_en": 0}}
RE_PIP = re.compile(r"(X\d+Y\d+)/(\w+)\.(\w+)$")
RE_FEAT = re.compile(r"(X\d+Y\d+)\.(\w+\.\w+)$")


def design_pips(routed):
    """routed pips as (src tile, feature name, dst wire)"""
    out = set()
    for m in json.load(open(routed))["modules"].values():
        for net in m.get("netnames", {}).values():
            r = net.get("attributes", {}).get("ROUTING", "").split(";")
            for w, pip in zip(r[0::3], r[1::3]):
                pm = RE_PIP.match(pip)
                if pm and "/" in w:
                    out.add((pm[1], f"{pm[2]}.{pm[3]}", tuple(w.split("/", 1))))
    return out


def main():
    fasm, routed, bel_file, pip_file, spec_file = sys.argv[1:6]
    bels, inc = read_bels(bel_file), read_pips(pip_file)
    sel, cfg = read_fasm(fasm, inc, bels)
    used = used_bels(routed)
    spec = pickle.load(open(spec_file, "rb"))["TileSpecs"]
    consts = {}
    build_graph(bels, inc, sel, cfg, spec, consts)
    bad, n = [], 0
    for (tile, z), (ty, p) in sorted(bels.items()):
        if ty in WANT and f"{tile}/{z}" not in used:
            n += 1
            bad += [f"{tile}.{port}={consts.get(p[port], '?')}" for port, v in WANT[ty].items()
                    if consts.get(p[port]) != v]
    dst = {}                                        # (src tile, feature) -> dst wire
    for l in open(pip_file):
        f = l.strip().split(",")
        if len(f) >= 6 and not l.startswith("#"):
            dst[f[0], f[5]] = (f[2], f[3])
    mine = design_pips(routed)
    wires = {d for _, _, d in mine}
    moved = [l.strip() for l in open(fasm) if (m := RE_FEAT.match(l.strip())) and (d := dst.get((m[1], m[2])))
             and d in wires and (m[1], m[2], d) not in mine]
    if len(sys.argv) > 6:
        base = [l.strip() for l in open(sys.argv[6])]
        final = {l.strip() for l in open(fasm)}
        lost = [l for l in base if l not in final]
        bsel = read_fasm(sys.argv[6], inc, bels)[0]
        chains = default_chains(bels, used, inc, bsel, spec, routed_wires(routed))
        moved += lost + [l for l in final - set(base) if (m := RE_FEAT.match(l)) and dst.get((m[1], m[2])) in chains]
    if bad or moved:
        print(f"TIE CHECK FAIL: {' '.join(bad) or 'ties ok'}; design wires driven off route: {' '.join(moved) or '-'}")
        sys.exit(1)
    print(f"TIE CHECK OK: {n} free SRAMs / RegFiles, no write possible; design routing unchanged")


if __name__ == "__main__":
    main()
