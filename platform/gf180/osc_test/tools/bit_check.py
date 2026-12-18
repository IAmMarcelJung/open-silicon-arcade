#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""bit_check.py <file.bit> <top_out.json> <bel.v3.txt> <pips.txt> <bitStreamSpec.bin> loops|noloops SPEC ...: check a
built osc_test bitstream from its config bits alone (decoded, not the fasm). SPEC as for osc_fasm.py:
  CELL=TILE.WIRE[+WIRE..]   the LUT CELL depends on exactly these loop wires and on pads (the inject pin)
  CELL@TILE.PORT[|PORT..]   one of the PORTs is driven by the LUT CELL
loops: combinational loops through the unused blocks of the taps exist; noloops: no loop through any unused block.
Also lists the pads each probe LUT drives. Exit 1 on any mismatch."""
import json
import pickle
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "common" / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "pr_test" / "tools"))
from bit_partial import NROWS, frames_of_bit, words  # noqa: E402
from loop_check import build_graph, loops, mux_source, owners, read_bels, read_pips, used_bels  # noqa: E402

WORD_BITS = 32
LUT_BITS = 16
LUT_INPUTS = ("I0", "I1", "I2", "I3")
MAX_HOPS = 300


def tile_bits(path):
    """{tile: config bits as one int}"""
    t = {}
    for (c, f), rows in frames_of_bit(words(path)).items():
        for r, w in enumerate(rows):
            k = f"X{c}Y{NROWS - 1 - r}"
            t[k] = t.get(k, 0) | w << (f * WORD_BITS)
    return t


def decode(path, ts, bels, inc):
    """config bits -> (sel, cfg) as loop_check.read_fasm gives them"""
    bits = tile_bits(path)
    sel, cfg = {}, {}
    for tile, feats in ts.items():
        v = bits.get(tile, 0)
        for name, pat in feats.items():
            if not any(int(x) for x in pat.values()) or not all(v >> i & 1 == int(x) for i, x in pat.items()):
                continue
            a, _, b = name.partition(".")
            if (tile, a) in bels and (tile, b) not in inc:
                cfg.setdefault((tile, a), {})[b] = "1"
            else:
                sel[tile, b] = a
    for key, c in cfg.items():                      # LUT INIT bits -> one string, MSB first
        if bels[key][0] == "FABULOUS_LC":
            c["INIT"] = "".join("1" if (f"INIT[{k}]" if k else "INIT") in c else "0" for k in reversed(range(LUT_BITS)))
    return sel, cfg


def source(w, inc, sel, spec, owner):
    """driver of wire w through the configured muxes: a BEL output, a constant, or None"""
    for _ in range(MAX_HOPS):
        if w in owner:
            return owner[w], w
        if w[1].startswith(("GND", "VCC")):
            return "const", w
        srcs = inc.get(w)
        if not srcs:
            return None, w
        w = mux_source(w, srcs, sel, spec)
        if w is None:
            return None, None
    return None, w


def main():
    bit, routed, bel_file, pip_file, spec_file, mode = sys.argv[1:7]
    bels, inc = read_bels(bel_file), read_pips(pip_file)
    spec = pickle.load(open(spec_file, "rb"))["TileSpecs"]
    sel, cfg = decode(bit, spec, bels, inc)
    owner, used = owners(bels), used_bels(routed)
    cells = {n: tuple(c["attributes"]["NEXTPNR_BEL"].split("/"))
             for m in json.load(open(routed))["modules"].values() for n, c in m.get("cells", {}).items()
             if "NEXTPNR_BEL" in c.get("attributes", {})}
    find = lambda n: next(b for c, b in cells.items() if c == n or c.endswith("." + n))  # noqa: E731
    bad, blocks = [], set()
    for a in sys.argv[7:]:
        if "@" in a:
            cell, s = a.split("@")
            tile, ports = s.split(".", 1)
            lut = "/".join(find(cell))
            hit = [q for q in ports.split("|")
                   if source(next(p[q] for (t, _), (_, p) in bels.items() if t == tile and q in p),
                             inc, sel, spec, owner)[0] == lut]
            print(f"bit_check: kick {cell} ({lut}) drives {tile}.{','.join(hit) or 'NOTHING'}")
            bad += [] if len(hit) == 1 else [f"kick {cell}"]
            continue
        cell, s = a.split("=")
        tile, wires = s.split(".", 1)
        want = {(tile, w) for w in wires.split("+")}
        key = find(cell)
        ports = bels[key][1]
        init = int(cfg.get(key, {}).get("INIT", "0"), 2)
        live = [k for k in range(len(LUT_INPUTS))
                if any((init >> i & 1) != (init >> (i ^ 1 << k) & 1) for i in range(LUT_BITS))]
        got = {k: source(ports[LUT_INPUTS[k]], inc, sel, spec, owner) for k in live}
        loop_src = {w for o, w in got.values() if o and o.startswith(tile + "/")}
        pads = [w for o, w in got.values() if o and o.startswith("X0Y")]
        blocks.add(owner[next(iter(want))])
        ok = loop_src == want and len(got) == len(want) + len(pads)
        print(f"bit_check: {cell} ({'/'.join(key)}, INIT {init:04x}) <- "
              + ", ".join(f"I{k}: {o} {w[1] if w else ''}" for k, (o, w) in got.items()) + ("" if ok else "  MISMATCH"))
        bad += [] if ok else [cell]
        out = ports["O"]
        drv = [f"{t}/{z}" for (t, z), (ty, p) in bels.items() if ty.startswith("IO_1")
               and source(p["I"], inc, sel, spec, owner)[1] == out
               and not source(p["T"], inc, sel, spec, owner)[1][1].startswith("VCC")]
        print(f"bit_check: {cell} drives pads {' '.join(drv) or 'NONE'}")
        bad += [] if drv else [f"{cell} pads"]
    g = build_graph(bels, inc, sel, cfg, spec)
    through = sorted({owner[w] for c in loops(g) for w in c if w in owner and owner[w] not in used})
    print(f"bit_check: loops through unused blocks: {' '.join(through) or 'none'}")
    if mode == "loops" and not blocks <= set(through) or mode == "noloops" and through:
        bad.append(f"loops ({mode})")
    if bad:
        print("BIT CHECK FAIL: " + ", ".join(bad))
        sys.exit(1)
    print(f"BIT CHECK OK ({mode})")


if __name__ == "__main__":
    main()
