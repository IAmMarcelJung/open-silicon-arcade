#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""loopsw_fasm.py <top.fasm> <top_out.json> <bel.v3.txt> <pips.txt> <bitStreamSpec.bin> [--json loop.json]:
patch the routed fasm of loopsw_test and check its loop (README.md "Loop").
1. Check: the RegFile RF_BEL is the design's, BD_reg off, no design net on its port B, and every B_ADR bit reaches back
   (through the mux each config selects, or its default) to WANT: B_ADR = {BD0, BD3, 0, BD1, BD0} = the unused-block
   loop of the blank fabric. Exactly one combinational loop runs through the block.
2. Taps: the BD wires of PROBES -> free inputs of the probe LUTs (shortest path over free muxes, as osc_fasm.py), INIT
   = FUNC of (inject, psel, taps). Checked after the patch: the loop is unchanged and the taps reach no input of a
   used block but the probes.
Prints every loop path and tap path with its model delay (tt3v30 pips); --json writes them and the block's B_ADR -> BD
read arcs (bel.v3.txt) for tools/loopsw_predict.py.
--reg (loopsw_top BD_REG = 1): BD_reg must be set; 1. and 2. run on the fasm without it (the same wires as a combinational
loop), and the final fasm must have no combinational loop through the block."""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "osc_test" / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "common" / "tools"))
from loop_check import lut_out, mux_source, read_fasm  # noqa: E402
from osc_fasm import PS, LUT_BITS, LUT_INPUTS, Fabric, analyse, closure, lut_cell, reverse, used_inputs  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pico"))   # loopsw_map (shared with the Pico)
from loopsw_map import B2_BEL, RF_BEL  # noqa: E402

RF_TYPE = "RegFile_32x4"
WANT = {"B_ADR0": "BD0", "B_ADR1": "BD1", "B_ADR2": 0, "B_ADR3": "BD3", "B_ADR4": "BD0"}
LOOP_BITS = ("BD0", "BD1", "BD3")
# probe cell -> (taps in input order after the design's inputs, output as f(inject, psel, *taps)); README.md "Probes"
PROBES = {
    "probe_a_l": (("BD0",), lambda inj, psel, b0: inj ^ b0),
    "probe_b_l": (("BD1", "BD3"), lambda inj, psel, b1, b3: inj ^ (b3 if psel else b1)),
}
DESIGN_IN = ("inject", "psel")       # probe LUT inputs from the design, in this order (I0, I1)
REG_FEATURE = "BD_reg"


def trace(fab, sel, d):
    """(source wire, path) of wire d: back through the selected (or default) mux inputs to a wire nothing drives"""
    p = [d]
    while d in fab.inc:
        s = mux_source(d, fab.inc[d], sel, fab.spec)
        if s is None or s in p:
            return None, p[::-1]
        p.append(s)
        d = s
    return d, p[::-1]


def ns(fab, p):
    return sum(fab.delay[a, b] for a, b in zip(p, p[1:])) / PS


def check_loop(fab, fasm, consts):
    """B_ADR sources of the RegFile -> {port: (want, got, path)}; exits on any mismatch"""
    tile, z = RF_BEL.split("/")
    ty, ports = fab.bels[tile, z]
    if ty != RF_TYPE or RF_BEL not in fab.used:
        sys.exit(f"loopsw_fasm: {RF_BEL} is not a RegFile of the design")
    sel, cfg = read_fasm(fasm, fab.inc, fab.bels)
    if "BD_reg" in cfg.get((tile, z), {}):
        sys.exit(f"loopsw_fasm: {RF_BEL} BD_reg set: no loop")
    out = {}
    for q, want in WANT.items():
        src, p = trace(fab, sel, ports[q])
        if want == 0:
            ok = consts.get(ports[q]) == 0
            got = f"const {consts.get(ports[q])}"
        else:
            ok = src == ports[want]
            got = f"{src[0]}.{src[1]}" if src else "none"
        if not ok:
            sys.exit(f"loopsw_fasm: {RF_BEL}.{q} <- {got}, want {want}: the loop changed")
        out[q] = (want, got, p)
    return out


def port_b_nets(routed):
    """the netlist wires port B of RF_BEL as the loop and nothing else: one net per WANT source (B_ADR2: the output of
    the constant-0 LUT B2_BEL), each used only by these ports; BD2 unconnected"""
    users = {}
    rf = b2 = None
    for m in json.load(open(routed))["modules"].values():
        for n, c in m.get("cells", {}).items():
            bel = c.get("attributes", {}).get("NEXTPNR_BEL")
            for q, bits in c.get("connections", {}).items():
                for b in bits:
                    users.setdefault(b, set()).add((n, q))
            if bel == RF_BEL:
                rf = (n, c)
            elif bel == B2_BEL.replace(".", "/") or bel == B2_BEL:
                b2 = (n, c)
    if rf is None or b2 is None or b2[1]["parameters"].get("INIT", "").strip("0"):
        return False
    n, c = rf
    con = c["connections"]
    for q, want in WANT.items():
        src = (n, want) if want else (b2[0], "O")
        net = con.get(q, [None])[0]
        exp = {(n, q2) for q2, w in WANT.items() if w == want} | {src}
        if net is None or users.get(net) != exp:
            return False
    return not con.get("BD2")


def lc_input_dead(fab, cfg, consts, w):
    """w is a LUT input (I0..I3, Ci) of an LC whose output does not depend on it (constants folded; Ci counts only
    with I0mux / IOmux, then in place of I0). Its carry path (Ci -> Co) stays in the graph."""
    for (t, z), (ty, p) in fab.bels.items():
        if ty != "FABULOUS_LC" or w not in p.values():
            continue
        c = cfg.get((t, z), {})
        ins = [p[x] for x in LUT_INPUTS]
        if {"I0mux", "IOmux"} & set(c):
            ins[0] = p["Ci"]
        return w not in lut_out(int(c.get("INIT", "0"), 2), ins, consts)[1]
    return False


def design_pins(fab, sel, routed, cell, probe):
    """{physical LUT input k: design input name}: nextpnr permutes LUT pins, so each pin's routed source is traced
    back and matched with the driver of the cell's I0 (inject) / I1 (psel) net"""
    mods = json.load(open(routed))["modules"].values()
    cells = {n: c for m in mods for n, c in m.get("cells", {}).items()}
    want = {(cells[cell]["connections"].get(f"I{k}") or [None])[0]: name for k, name in enumerate(DESIGN_IN)}
    drv = {}
    for c in cells.values():
        for q, bits in c.get("connections", {}).items():
            if c.get("port_directions", {}).get(q) == "output" and bits and bits[0] in want:
                drv[c["attributes"]["NEXTPNR_BEL"]] = want[bits[0]]
    out = {}
    for k, q in enumerate(LUT_INPUTS):
        src, _ = trace(fab, sel, fab.bels[probe][1][q])
        if src is not None and fab.owner.get(src) in drv:
            out[k] = drv[fab.owner[src]]
    if sorted(out.values()) != sorted(n for b, n in want.items() if b is not None):
        sys.exit(f"loopsw_fasm: {cell}: design inputs on pins {out}, want {sorted(want.values())}")
    return out


def tap(fab, sel, g, loop, cell, taps, func, taken, routed):
    """route taps (BD wires) to the free inputs of the probe LUT cell -> (fasm lines, paths)"""
    tile, z = RF_BEL.split("/")
    ports = fab.bels[tile, z][1]
    probe = lut_cell(fab, cell)
    pins = {fab.bels[probe][1][q]: k for k, q in enumerate(LUT_INPUTS)}
    dpins = design_pins(fab, sel, routed, cell, probe)
    design_ks = list(dpins)
    outs = {ports[q] for q in ports if q.startswith("BD")}
    blocked = (set(sel) | closure(reverse(g), loop) | set(loop) | taken
               | {w for (t, zz), (_, p) in fab.bels.items() if (t, zz) != probe for w in p.values() if w not in outs})
    lines, paths, ks = [], [], []
    for q in taps:
        p = fab.path(ports[q], {w for w in pins if pins[w] not in ks + design_ks}, blocked)
        if p is None:
            sys.exit(f"loopsw_fasm: no free path from {RF_BEL}.{q} to {cell}")
        muxes = [(a, b) for a, b in zip(p, p[1:]) if len(fab.inc[b]) > 1]
        if any(a[0] != b[0] for a, b in muxes):
            sys.exit("loopsw_fasm: mux across tiles")
        lines += [f"{b[0]}.{a[1]}.{b[1]}" for a, b in muxes]
        blocked |= set(p[1:])
        taken |= set(p[1:])
        ks.append(pins[p[-1]])
        paths.append(p)
    # design inputs on their physical pins (design_pins); unconnected ones read 0
    init = 0
    for i in range(LUT_BITS):
        bit = [i >> k & 1 for k in range(len(LUT_INPUTS))]
        dv = {name: bit[k] for k, name in dpins.items()}
        init |= func(*[dv.get(n, 0) for n in DESIGN_IN], *[bit[k] for k in ks]) << i
    lines.append(f"{probe[0]}.{probe[1]}.INIT[{LUT_BITS - 1}:0] = {LUT_BITS}'b{init:0{LUT_BITS}b}")
    return lines, paths, f"{probe[0]}.{probe[1]}.INIT[", fab.bels[probe][1]["O"]


def check_probes(fab, fasm, routed):
    """final fasm: every probe LUT pin traces back to its design input or its tap, and the INIT is FUNC of them"""
    sel, cfg = read_fasm(fasm, fab.inc, fab.bels)
    tile, z = RF_BEL.split("/")
    bd = {w: q for q, w in fab.bels[tile, z][1].items() if q.startswith("BD")}
    for cell, (taps, func) in PROBES.items():
        probe = lut_cell(fab, cell)
        dpins = design_pins(fab, sel, routed, cell, probe)
        tpins, other = {}, []
        for k, q in enumerate(LUT_INPUTS):
            src, _ = trace(fab, sel, fab.bels[probe][1][q])
            if src in bd and bd[src] in taps:
                tpins[bd[src]] = k
            elif k not in dpins:
                other.append(k)                 # default-mux input: the INIT must ignore it
        if sorted(tpins) != sorted(taps):
            sys.exit(f"loopsw_fasm: {cell}: taps {tpins}, want {taps}")
        init = 0
        for i in range(LUT_BITS):
            bit = [i >> k & 1 for k in range(len(LUT_INPUTS))]
            dv = {name: bit[k] for k, name in dpins.items()}
            init |= func(*[dv.get(n, 0) for n in DESIGN_IN], *[bit[tpins[q]] for q in taps]) << i
        got = int(cfg.get(probe, {}).get("INIT", "0"), 2)
        if got != init:
            sys.exit(f"loopsw_fasm: {cell}: INIT {got:016b}, want {init:016b}")
        if any((init >> i & 1) != (init >> (i ^ 1 << k) & 1) for k in other for i in range(LUT_BITS)):
            sys.exit(f"loopsw_fasm: {cell}: INIT depends on an unrouted input")


def split_reg(fasm):
    """--reg: (fasm path without RF_BEL's BD_reg line, that line); exits unless there is exactly one"""
    pre = RF_BEL.replace("/", ".") + "." + REG_FEATURE
    lines = open(fasm).readlines()
    reg = [l for l in lines if l.strip() == pre]
    if len(reg) != 1:
        sys.exit(f"loopsw_fasm: --reg: {len(reg)} lines {pre}, want 1")
    comb = fasm + ".comb"
    with open(comb, "w") as f:
        f.write("".join(l for l in lines if l not in reg))
    return comb, reg[0]


def check_reg(fab, fasm):
    """--reg: the final fasm has no combinational loop through RF_BEL"""
    tile, z = RF_BEL.split("/")
    ports = set(fab.bels[tile, z][1].values())
    _, _, found = analyse(fasm, fab.bels, fab.inc, fab.spec)
    if any(ports & set(c) for c in found):
        sys.exit(f"loopsw_fasm: --reg: a combinational loop through {RF_BEL}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("fasm")
    ap.add_argument("routed")
    ap.add_argument("bel")
    ap.add_argument("pips")
    ap.add_argument("spec")
    ap.add_argument("--json")
    ap.add_argument("--check", action="store_true", help="only check the final fasm: loop, probe taps and INITs")
    ap.add_argument("--reg", action="store_true", help="port B read registered (BD_reg): no combinational loop")
    a = ap.parse_args()
    fab = Fabric(a.bel, a.pips, a.spec, a.routed)
    final, reg_line = a.fasm, ""
    if a.reg:
        a.fasm, reg_line = split_reg(final)
    consts = {}
    sel, g0, found = analyse(a.fasm, fab.bels, fab.inc, fab.spec, consts)
    tile, z = RF_BEL.split("/")
    ports = fab.bels[tile, z][1]
    hit = [c for c in found if ports["BD0"] in c]
    if len(hit) != 1 or any(ports[q] not in hit[0] for q in LOOP_BITS):
        sys.exit(f"loopsw_fasm: {len(hit)} loops through {RF_BEL}.BD0, want 1 with {' '.join(LOOP_BITS)}")
    loop = set(hit[0])
    if sum(1 for c in found if set(c) & {w for w in ports.values()}) != 1:
        sys.exit(f"loopsw_fasm: more than one loop through {RF_BEL}")
    if not port_b_nets(a.routed):
        sys.exit(f"loopsw_fasm: port B of {RF_BEL} is not wired as the loop alone")
    adr0 = check_loop(fab, a.fasm, consts)
    if a.check:
        check_probes(fab, a.fasm, a.routed)
        if a.reg:
            check_reg(fab, final)
            os.remove(a.fasm)
        kind = "registered (BD_reg)" if a.reg else "one loop"
        print(f"LOOPSW CHECK OK: {kind} through {RF_BEL} ({len(loop)} wires) on the blank fabric's paths; probe taps "
              "and INITs as specified")
        return
    reach0 = closure(g0, [w for c in found for w in c])
    add, drop, done, taken = [], [], [], set()
    for cell, (taps, func) in PROBES.items():
        lines, paths, init, out = tap(fab, sel, g0, loop, cell, taps, func, taken, a.routed)
        add += lines
        drop.append(init)
        done.append((cell, taps, paths, out))
    text = [l for l in open(a.fasm) if not l.startswith(tuple(drop))]
    new = a.fasm + ".lsw"
    with open(new, "w") as f:
        f.write("".join(text) + "".join(x + "\n" for x in add))
    _, g1, found1 = analyse(new, fab.bels, fab.inc, fab.spec)
    if len(found1) != len(found) or not any(loop == set(c) for c in found1):
        sys.exit("loopsw_fasm: the loops changed")
    c1 = {}
    analyse(new, fab.bels, fab.inc, fab.spec, c1)
    adr1 = check_loop(fab, new, c1)
    if [v[2] for v in adr1.values() if v[0]] != [v[2] for v in adr0.values() if v[0]]:
        sys.exit("loopsw_fasm: loop paths changed")
    allowed = set()
    for cell, taps, paths, out in done:
        allowed |= {w for p in paths for w in p} | closure(g1, [out])
    reach1 = closure(g1, [w for c in found1 for w in c])
    _, cfg1 = read_fasm(new, fab.inc, fab.bels)
    c1 = {}
    analyse(new, fab.bels, fab.inc, fab.spec, c1)
    live = {w for w in used_inputs(a.bel, fab.used) if not lc_input_dead(fab, cfg1, c1, w)}
    if extra := (reach1 - reach0 - allowed) & live:
        sys.exit(f"loopsw_fasm: the taps reach inputs of used blocks: {sorted(extra)[:8]}")
    if a.reg:
        with open(new, "a") as f:
            f.write(reg_line)
        check_reg(fab, new)
        os.remove(a.fasm)
    os.replace(new, final)

    def show(p):
        return " -> ".join(f"{t}.{w}" for t, w in p) + f", {ns(fab, p):.1f} ns"
    print(f"loopsw_fasm: loop through {RF_BEL}: {len(loop)} wires, {len(found)} loops in the design")
    for q, (want, got, p) in adr0.items():
        print(f"  {q} <- {want if want else got}" + (f": {show(p)}" if want else ""))
    arc, cur = {}, False
    for f in (l.strip().split(",") for l in open(a.bel)):
        if f[0] == "BelBegin":
            cur = f"{f[1]}/{f[2]}" == RF_BEL
        elif cur and f[0] == "Delay" and f[1].startswith("B_ADR") and f[2].startswith("BD"):
            arc.setdefault(f[1], {})[f[2]] = float(f[3])
    rep = {"read_arc": arc, "loop_wires": len(loop), "adr": {q: {"src": w, "ns": ns(fab, p) if w else None,
                                                  "path": [f"{t}.{x}" for t, x in p] if w else None}
                                              for q, (w, _, p) in adr0.items()}, "taps": {}}
    for cell, taps, paths, out in done:
        print(f"loopsw_fasm: {cell} taps {' '.join(taps)}:")
        for q, p in zip(taps, paths):
            print("  " + show(p))
            rep["taps"][f"{cell}.{q}"] = ns(fab, p)
    print(f"loopsw_fasm: {len(add)} features, loop unchanged")
    if a.json:
        with open(a.json, "w") as f:
            json.dump(rep, f, indent=1)


if __name__ == "__main__":
    main()
