#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""osc_fasm.py <top.fasm> <top_out.json> <bel.v3.txt> <pips.txt> <bitStreamSpec.bin> SPEC ...: patch the routed fasm.
  CELL=TILE.WIRE[+WIRE..]  tap: output wires of one unused block (e.g. X6Y12.Q7+Q6, MULADD) on a combinational loop
                           through it -> free inputs of the probe LUT CELL; the LUT = XOR of the tapped inputs and of
                           the inputs the design routed (osc_test_top: the inject pin)
  CELL@TILE.PORT[|PORT..]  kick: the output of the LUT CELL -> the first PORT (input of an unused block, not on a
                           loop, not kicked yet) a free path reaches. A constant-0 port is unchanged while kick = 0;
                           a port the design drove through default muxes is detached from the design.
Paths: shortest over free muxes. Free = not routed by the design or another path, on no loop, not feeding a loop
(but the kick target), no input of another block. Checked after the patch: the loops are unchanged and the taps reach
no input of a used block but the probe's."""
import json
import os
import pickle
import sys
from collections import defaultdict, deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "common" / "tools"))
from loop_check import build_graph, loops, owners, read_bels, read_fasm, read_pips, used_bels  # noqa: E402

LUT_INPUTS = ("I0", "I1", "I2", "I3")
LUT_BITS = 16
PIP_DELAY_COL = 4           # pips.txt: delay in ps
PS = 1000
KICK_BLOCKS = ("MULADD", "RegFile_32x4")


def xor_init(ks):
    """INIT of a LUT4 whose output = XOR of inputs ks"""
    return "".join(str(sum(i >> k & 1 for k in ks) & 1) for i in reversed(range(LUT_BITS)))


def used_inputs(bel_file, used):
    """input wires of the BELs the design uses"""
    out, cur = set(), None
    for f in (l.strip().split(",") for l in open(bel_file)):
        if f[0] == "BelBegin":
            cur = f"{f[1]}/{f[2]}" in used
        elif f[0] == "I" and len(f) == 3 and cur:
            out.add(tuple(f[2].split(".", 1)))
    return out


def closure(g, start):
    seen, q = set(start), deque(start)
    while q:
        for y in g.get(q.popleft(), ()):
            if y not in seen:
                seen.add(y)
                q.append(y)
    return seen


def analyse(fasm, bels, inc, spec, consts=None):
    sel, cfg = read_fasm(fasm, inc, bels)
    g = build_graph(bels, inc, sel, cfg, spec, consts)
    return sel, g, loops(g)


class Fabric:
    def __init__(self, bel_file, pip_file, spec_file, routed):
        self.bels, self.inc = read_bels(bel_file), read_pips(pip_file)
        self.delay = {}
        for l in open(pip_file):
            f = l.split(",")
            if len(f) > PIP_DELAY_COL and not l.startswith("#"):
                self.delay[(f[0], f[1]), (f[2], f[3])] = int(f[PIP_DELAY_COL])
        self.spec = pickle.load(open(spec_file, "rb"))["TileSpecs"]
        self.used = used_bels(routed)
        self.owner = owners(self.bels)
        self.fwd = defaultdict(list)
        for d, srcs in self.inc.items():
            for s in srcs:
                self.fwd[s].append(d)
        self.cells = {n: tuple(c["attributes"]["NEXTPNR_BEL"].split("/"))
                      for m in json.load(open(routed))["modules"].values() for n, c in m.get("cells", {}).items()
                      if "NEXTPNR_BEL" in c.get("attributes", {})}

    def path(self, src, pins, blocked):
        """shortest pip path src -> one of pins, avoiding blocked wires"""
        prev, q = {src: None}, deque([src])
        while q:
            x = q.popleft()
            for d in sorted(self.fwd[x]):
                if d in prev or d in blocked or d[1].startswith(("GND", "VCC")):
                    continue
                prev[d] = x
                if d in pins:
                    p = [d]
                    while prev[p[-1]] is not None:
                        p.append(prev[p[-1]])
                    return p[::-1]
                q.append(d)
        return None


def lut_cell(fab, cell):
    hit = [b for c, b in fab.cells.items() if c == cell or c.endswith("." + cell)]
    if len(hit) != 1:
        sys.exit(f"osc_fasm: cell {cell}: {len(hit)} matches")
    if fab.bels[hit[0]][0] != "FABULOUS_LC":
        sys.exit(f"osc_fasm: {cell} is not a LUT")
    return hit[0]


def reverse(g):
    rev = defaultdict(list)
    for a, bs in g.items():
        for b in bs:
            rev[b].append(a)
    return rev


def kick(fab, cell, spec, sel, g, found, taken, consts):
    """one kick: (fasm lines, path, port, its old source: 'const 0' / 'design')"""
    src = fab.bels[lut_cell(fab, cell)][1]["O"]
    tile, ports = spec.split(".", 1)
    loop_w = {w for c in found for w in c}
    feeds = closure(reverse(g), loop_w)
    belw = {w for _, p in fab.bels.values() for w in p.values()}
    for port in ports.split("|"):
        key = next((k for k in fab.bels if k[0] == tile and port in fab.bels[k][1]), None)
        if key is None or fab.bels[key][0] not in KICK_BLOCKS or f"{key[0]}/{key[1]}" in fab.used:
            sys.exit(f"osc_fasm: {tile}.{port}: no input of an unused RegFile / multiplier")
        dst = fab.bels[key][1][port]
        if dst in loop_w or dst in taken or consts.get(dst, 0) != 0:
            continue
        chain = [dst]                       # hard wires up to the mux that feeds the port
        while len(fab.inc.get(chain[-1], ())) == 1:
            chain.append(fab.inc[chain[-1]][0])
        if any(w in sel for w in chain):
            continue
        blocked = (set(sel) | feeds | taken | belw) - set(chain) - {src}
        p = fab.path(src, {chain[-1]}, blocked)
        if p is None:
            continue
        muxes = [(a, b) for a, b in zip(p, p[1:]) if len(fab.inc[b]) > 1]
        if any(a[0] != b[0] for a, b in muxes):
            sys.exit("osc_fasm: mux across tiles")
        p += chain[-2::-1]
        taken |= set(p[1:])
        return [f"{b[0]}.{a[1]}.{b[1]}" for a, b in muxes], p, port, "const 0" if dst in consts else "design"
    sys.exit(f"osc_fasm: no free path from {cell} to any of {spec}")


def design_driven(fab, g, found, consts, blocks, kicked):
    """inputs of the tapped blocks that design cells (not the kicks) drive through default muxes"""
    loop_w = {w for c in found for w in c} | kicked
    rev = reverse(g)
    out = []
    for b in sorted(blocks):
        for q, w in fab.bels[tuple(b.split("/"))][1].items():
            if w in fab.owner or w in loop_w or w in consts:
                continue
            src = {fab.owner[a] for a in closure(rev, [w]) if a in fab.owner} & fab.used
            if src:
                out.append(f"{b}.{q}")
    return out


def tap(fab, cell, spec, sel, g, found, taken):
    """one probe: (fasm lines, paths, loop, block, LUT output wire)"""
    probe = lut_cell(fab, cell)
    pins = {fab.bels[probe][1][q]: k for k, q in enumerate(LUT_INPUTS)}
    design_ks = [k for p, k in pins.items() if p in sel]
    tile, wires = spec.split(".", 1)
    srcs = [(tile, w) for w in wires.split("+")]
    block = fab.owner.get(srcs[0])
    if block is None or block in fab.used or any(fab.owner.get(s) != block for s in srcs):
        sys.exit(f"osc_fasm: {spec}: not outputs of one unused block")
    hit = [set(c) for c in found if srcs[0] in c]
    if not hit or any(s not in hit[0] for s in srcs):
        sys.exit(f"osc_fasm: {spec}: not all on one combinational loop (registered or routed?)")
    loop = hit[0]
    outs = {w for w, o in fab.owner.items() if o == block}
    blocked = (set(sel) | closure(reverse(g), loop) | {w for c in found for w in c} | taken
               | {w for (t, z), (_, p) in fab.bels.items() if (t, z) != probe for w in p.values() if w not in outs})
    lines, paths, ks = [], [], []
    for s in srcs:
        p = fab.path(s, {w for w in pins if pins[w] not in ks + design_ks}, blocked)
        if p is None:
            sys.exit(f"osc_fasm: no free path from {s[0]}.{s[1]} to {cell}")
        muxes = [(a, b) for a, b in zip(p, p[1:]) if len(fab.inc[b]) > 1]
        if any(a[0] != b[0] for a, b in muxes):
            sys.exit("osc_fasm: mux across tiles")
        lines += [f"{b[0]}.{a[1]}.{b[1]}" for a, b in muxes]
        blocked |= set(p[1:])
        taken |= set(p[1:])
        ks.append(pins[p[-1]])
        paths.append(p)
    lines.append(f"{probe[0]}.{probe[1]}.INIT[{LUT_BITS - 1}:0] = {LUT_BITS}'b{xor_init(ks + design_ks)}")
    return lines, paths, loop, block, fab.bels[probe][1]["O"], f"{probe[0]}.{probe[1]}.INIT["


def main():
    fasm, routed, bel_file, pip_file, spec_file = sys.argv[1:6]
    fab = Fabric(bel_file, pip_file, spec_file, routed)
    consts = {}
    sel, g0, found = analyse(fasm, fab.bels, fab.inc, fab.spec, consts)
    reach0 = closure(g0, [w for c in found for w in c])
    add, drop, done, kicks, taken = [], [], [], [], set()
    for a in sys.argv[6:]:
        if "@" in a:
            cell, spec = a.split("@")
            lines, p, port, old = kick(fab, cell, spec, sel, g0, found, taken, consts)
            add += lines
            kicks.append((cell, f"{spec.split('.')[0]}.{port} (was {old})", p))
            continue
        cell, spec = a.split("=")
        lines, paths, loop, block, out, init = tap(fab, cell, spec, sel, g0, found, taken)
        add += lines
        drop.append(init)
        done.append((cell, block, paths, loop, out))
    text = [l for l in open(fasm) if not l.startswith(tuple(drop))]
    new = fasm + ".osc"
    with open(new, "w") as f:
        f.write("".join(text) + "".join(a + "\n" for a in add))
    _, g1, found1 = analyse(new, fab.bels, fab.inc, fab.spec)
    if len(found1) != len(found):
        sys.exit(f"osc_fasm: loops {len(found)} -> {len(found1)}")
    allowed = set()
    for cell, block, paths, loop, out in done:
        if not any(loop == set(c) for c in found1):
            sys.exit(f"osc_fasm: the loop through {block} changed")
        allowed |= {w for p in paths for w in p} | closure(g1, [out])
    reach1 = closure(g1, [w for c in found1 for w in c])
    if extra := (reach1 - reach0 - allowed) & used_inputs(bel_file, fab.used):
        sys.exit(f"osc_fasm: the taps reach inputs of used blocks: {sorted(extra)[:8]}")
    os.replace(new, fasm)
    def show(p):
        ns = sum(fab.delay[a, b] for a, b in zip(p, p[1:])) / PS
        return " -> ".join(f"{t}.{w}" for t, w in p) + f", {ns:.1f} ns"
    for cell, block, paths, loop, out in done:
        print(f"osc_fasm: {cell} = XOR of {len(paths)} wires of the loop through {block} ({len(loop)} wires) and the "
              "design inputs:")
        for p in paths:
            print("  " + show(p))
    for cell, spec, p in kicks:
        print(f"osc_fasm: kick {cell} -> {spec}: " + show(p))
    c1 = {}
    _, g1c, _ = analyse(fasm, fab.bels, fab.inc, fab.spec, c1)
    dd = design_driven(fab, g1c, found1, c1, {b for _, b, *_ in done}, {p[-1] for *_, p in kicks})
    print(f"osc_fasm: inputs still driven by design cells (they kick the loops while the clock runs): "
          f"{' '.join(dd) or 'none'}")
    print(f"osc_fasm: {len(add)} features, {len(found)} loops unchanged")


if __name__ == "__main__":
    main()
