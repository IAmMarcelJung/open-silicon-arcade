#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""skew2_model.py <design_out.json> <.FABulous dir: pips.txt (int ps) + bel.v3.txt> <clk map json> [--json out]
Model prediction for skew2_test on the routed design (same placement and routing as the bitstream). Path delays and
LUT arcs as ../skew_test/tools/skew_model.py (its Design class: physical LUT pins, integer-ps pips):
  taps  per chain, row and pad length L: D (ideal clock), dclk = clk(capture) - clk(launch), T(k) = D - k * dclk,
        n_term = route segments on the path that turn round in a terminal tile (Y0 / Y13), elements = the path's
        cells with route + arc (launch-row taps only). L by case analysis on the pad muxes (tools/skew2_map.py).
  rings per ring: one trip round the loop (route + LUT arc per stage) = half period; model period = 2 x trip (the model
        has one delay per arc for both edges); per stage route class (in-tile / vertical / terminal).
  other paths (everything but chain, pad and ring cells), k = 0 and 1: slowest single-clk path, slowest BAUD_DIV-clk
        path (a path from or to a tick-enabled control flop, except from the every-clk flops FAST_NETS), smallest hold
        slack. Paths into the probe's toggle-reset copies are single-clk whatever their start (col_hold from the mode
        register: both half columns must release in the same clk).
Variant: env SKEW2_VARIANT (tools/skew2_map.py); the JSON names it (key "variant", left out for v2: pinned output)."""
import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "skew_test" / "tools"))
import skew_model as sm  # noqa: E402
from skew2_map import COLS, DIRS, LAUNCH, TAP_ROWS, N_PAD, N_L, RINGS, VARIANT, VARIANTS, chains  # noqa: E402

KS = (0.0, 0.3, 1.0)
NS_PER_US = 1000.0
BAUD_DIV = 16                     # rtl/skew2_ctrl.sv
CAP = {"up": "eu", "dn": "ed"}
FIRST_PAD_IN, FIRST_TOG_IN = "I0", "I1"     # first chain node: I0 = P3, I1 = toggle (syn/gen_probe.py)
PAD_PREV_IN, PAD_TOG_IN = "I0", "I1"        # P2, P3: I0 = previous stage, I1 = toggle
# every-clk flops that feed tick-enabled flops in every clk (their paths into those stay single clk). The edge counter
# path (rsmp -> inc -> cnt) has no EN, so it is single clk anyway; cnt is frozen while the frame reads it (multi clk).
sm.FAST_NETS = re.compile(r"^(u\.)?(tick|tick_pre|bc|en_idx|en_crc|en_end)(\[\d+\])?$")
PROBE_RE = re.compile(r"(_(up|dn)(_pad\d+)?_l|ring[A-Z]\d+_l)$")      # chain, pad and ring cells
RST_COPY_RE = re.compile(r"_rs\d+_l$")
TERM_RE = re.compile(r"^X\d+Y(0|13)/")
TILE_RE = re.compile(r"^X(\d+)Y(\d+)$")


class Design2(sm.Design):
    def __init__(self, routed, pips, bels, clk):
        super().__init__(routed, pips, bels, clk)
        self.short = {cn.split(".")[-1]: cn for cn in self.cells}
        self.term = self._turnarounds(routed, pips)

    def _turnarounds(self, routed, pips):
        """(driver cell, sink cell, sink port) -> number of route segments into and out of a terminal tile"""
        d = json.load(open(routed))
        mod = next(v for v in d["modules"].values() if v.get("attributes", {}).get("top"))
        drv, sinks = {}, {}
        for cn, c in self.cells.items():
            for port, bits in c["connections"].items():
                for b in bits:
                    if isinstance(b, int):
                        if c["port_directions"].get(port) == "output":
                            drv[b] = cn
                        else:
                            sinks.setdefault(b, []).append((cn, port))
        out = {}
        for n in mod["netnames"].values():
            if "ROUTING" not in n.get("attributes", {}) or len(n["bits"]) != 1 or n["bits"][0] not in drv:
                continue
            t = n["attributes"]["ROUTING"].split(";")
            parent = {t[i]: t[i + 1] for i in range(0, len(t) - 2, 3) if t[i + 1]}
            for sc, sp in sinks.get(n["bits"][0], []):
                tile, letter = self.cells[sc]["attributes"]["NEXTPNR_BEL"].split("/")
                be = self.bel[sc]
                w = next((x for x in (f"{tile}/{letter}_PERM_{sp}", be["pin"].get(sp) if be else None)
                          if x and x in parent), None)
                wires = []
                while w in parent:
                    wires.append(w)
                    p = parent[w]
                    w = "/".join(p.split("/")[:2]) if p.count("/") >= 3 else f"{p.split('/')[0]}/{p.split('/', 1)[1].split('.')[0]}"
                out[(drv[n["bits"][0]], sc, sp)] = sum(1 for a, b in zip(wires, wires[1:])
                                                        if TERM_RE.match(b) and not TERM_RE.match(a))
        return out

    def crit(self, start, end_cell, allow):
        """longest start-flop -> end_cell path (physical pins, ideal clock): (D, [(cell, in port, route, arc)])"""
        best, prev = {}, {}
        stack = [((start, "Q"), self.c2q(start))]
        res = None
        while stack:
            (cn, port), t = stack.pop()
            for (sc, sp), w in self.edges.get((cn, port), []):
                a = t + w
                if sc == end_cell:
                    su = self.setup(sc, sp, True)
                    if su and (res is None or a + su[0] > res[0]):
                        res = (a + su[0], sp, cn, w, su[0])
                    continue
                if best.get((sc, sp), -1.0) >= a:
                    continue
                best[(sc, sp)] = a
                prev[(sc, sp)] = (cn, w)
                if self.setup(sc, sp, True) is not None and self.c2q(sc) is not None:
                    continue
                for z, dl in self.arcs(sc, sp, True, allow):
                    stack.append(((sc, z), a + dl))
        if res is None:
            return None, []
        dd, sp, cn, w, su = res
        hops = [(end_cell, sp, w, su)]
        while cn != start:
            arr = {p: best[(cn, p)] + max((dl for z, dl in self.arcs(cn, p, True, allow) if z == "O"), default=-1e9)
                   for c2, p in best if c2 == cn}
            p = max(arr, key=arr.get)
            arc = max(dl for z, dl in self.arcs(cn, p, True, allow) if z == "O")
            src, w = prev[(cn, p)]
            hops.append((cn, p, w, arc))
            cn = src
        hops.append((start, "Q", 0.0, self.c2q(start)))
        return dd, hops[::-1]

    def nterm(self, hops):
        return sum(self.term.get((a[0], b[0], b[1]), 0) for a, b in zip(hops, hops[1:]))

    def ring(self, name):
        """one trip round ring `name`: [(cell, in port, route ns, arc ns, route class)]"""
        n = len(RINGS[name])
        cells = [self.short[f"ring{name}{k}_l"] for k in range(n)]
        out = []
        for k, cn in enumerate(cells):
            src = cells[k - 1]
            (sp, w), = [(p, w) for (sc, p), w in self.edges.get((src, "O"), []) if sc == cn]
            arc = max(dl for z, dl in self.arcs(cn, sp, True) if z == "O")
            ta, tb = self.tile(src), self.tile(cn)
            cls = "in-tile" if ta == tb else "vertical"
            if self.term.get((src, cn, sp)):
                cls = "terminal"
            out.append((cn.split(".")[-1], sp, w, arc, cls))
        return out

    def other_paths2(self, k, phys):
        """slowest setup and smallest hold over all paths that avoid chain, pad and ring cells"""
        probe = {cn for cn in self.cells if PROBE_RE.search(cn)}
        worst, multi, hold = (0.0, None), (0.0, None), (float("inf"), None)
        for cn in self.cells:
            q = self.c2q(cn) if self.bel[cn] else None
            if q is None or "Q" not in self.cells[cn]["connections"] or cn in probe:
                continue
            cl = k * self.clk.get(self.tile(cn), 0.0)
            hi, lo = {}, {}
            stack = [((cn, "Q"), q, q, ())]
            while stack:
                (c, p), tmax, tmin, trail = stack.pop()
                for (sc, sp), w in self.edges.get((c, p), []):
                    if sc in probe:
                        continue
                    amax, amin = tmax + w, tmin + w
                    tr = trail + (f"{self.tile(sc)}:{sp}@{amax:.1f}",)
                    su = self.setup(sc, sp, phys) if self.c2q(sc) is not None else None
                    if su is not None:
                        cc = k * self.clk.get(self.tile(sc), 0.0)
                        per = amax + cl - cc + su[0]
                        name = f"{self.label(cn)} -> {self.label(sc)}.{sp} [{self.tile(cn)} {' '.join(tr)}]"
                        single = RST_COPY_RE.search(sc) or not (
                            (cn in self.tick_ff or sc in self.tick_ff) and cn not in self.fast_ff)
                        if not single:
                            if per / BAUD_DIV > multi[0]:
                                multi = (per / BAUD_DIV, name)
                        elif per > worst[0]:
                            worst = (per, name)
                        sl = amin + cl - cc - su[1]
                        if sl < hold[0]:
                            hold = (sl, name)
                        continue
                    if hi.get((sc, sp), -1.0) >= amax and lo.get((sc, sp), 1e9) <= amin:
                        continue
                    hi[(sc, sp)] = max(hi.get((sc, sp), -1.0), amax)
                    lo[(sc, sp)] = min(lo.get((sc, sp), 1e9), amin)
                    for z, dl in self.arcs(sc, sp, phys):
                        stack.append(((sc, z), amax + dl, amin + dl, tr))
        return worst, multi, hold


def allow_map(dz, c, d, L):
    """logical input each pad mux / first node takes for pad length L"""
    yl = LAUNCH[d]
    first = dz.short[f"c{c}y{yl}_{d}_l"]
    pad = {k: dz.short[f"c{c}_{d}_pad{k}_l"] for k in range(2, N_PAD + 1)}
    a = {first: FIRST_TOG_IN if L == 0 else FIRST_PAD_IN}
    for k in range(2, N_PAD + 1):                 # P_k takes the toggle when L = N_PAD - k + 1, its prev when L is more
        lk = N_PAD - k + 1
        if L == lk:
            a[pad[k]] = PAD_TOG_IN
        elif L > lk:
            a[pad[k]] = PAD_PREV_IN
    return a


def taps(dz):
    out = []
    for ci, (c, d) in enumerate(chains()):
        yl = LAUNCH[d]
        start = dz.short[f"c{c}y{yl}_tog_l"]
        for y in TAP_ROWS[d]:
            end = dz.short[f"c{c}y{y}_{CAP[d]}_l"]
            dclk = dz.clk[dz.tile(end)] - dz.clk[dz.tile(start)]
            for L in range(N_L):
                al = allow_map(dz, c, d, L)
                dp, hops = dz.crit(start, end, al)
                dl, _ = dz.path(start, end, False, al)
                t = {"col": c, "dir": d, "row": y, "L": L, "D": round(dp, 2), "D_log": round(dl, 2),
                     "dclk": round(dclk, 2), "n_term": dz.nterm(hops), "pin": dz.pin(end, hops[-1][1], True),
                     "T": {str(k): round(dp - k * dclk, 2) for k in KS}}
                if y == yl:
                    t["elements"] = [[h[0].split(".")[-1], h[1], round(h[2], 2), round(h[3], 2)] for h in hops]
                out.append(t)
    return out


def rings(dz):
    out = {}
    for name in RINGS:
        st = dz.ring(name)
        trip = sum(s[2] + s[3] for s in st)
        cls = {}
        for s in st:
            cls.setdefault(s[4], [0, 0.0])
            cls[s[4]][0] += 1
            cls[s[4]][1] += s[2]
        out[name] = {"stages": len(st), "trip_ns": round(trip, 2), "period_ns": round(2 * trip, 2),
                     "f_mhz": round(NS_PER_US / (2 * trip), 4), "route_ns": round(sum(s[2] for s in st), 2),
                     "lut_ns": round(sum(s[3] for s in st), 2),
                     "classes": {k: {"n": v[0], "route_ns": round(v[1], 2)} for k, v in cls.items()},
                     "stage": [[s[0], s[1], round(s[2], 2), round(s[3], 2), s[4]] for s in st]}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("routed", type=Path)
    ap.add_argument("model", type=Path)
    ap.add_argument("clk", type=Path)
    ap.add_argument("--json", type=Path, help="write taps + rings as JSON (host reader input)")
    a = ap.parse_args()
    pips, bels = sm.load_model(a.model)
    dz = Design2(a.routed, pips, bels, json.load(open(a.clk)))
    tt, rr = taps(dz), rings(dz)
    print("# skew2_test model prediction (tt3v30, physical LUT pins). T(k) = fail period ns, f = MHz; L = pad length;")
    print("# k = clock-ripple scale (0 = ideal clock as nextpnr, 1 = computed ripple), dclk = clk(capture) - clk(launch),")
    print("# nt = route segments turning round in a terminal tile")
    print("col dir row L  D_log      D   dclk nt " + " ".join(f"  T(k={k}) f(k={k})" for k in KS))
    for t in tt:
        print(f"X{t['col']:<2} {t['dir']:3} Y{t['row']:<2} {t['L']} {t['D_log']:6.1f} {t['D']:6.1f} {t['dclk']:6.2f} "
              f"{t['n_term']:2} " + " ".join(f"{t['T'][str(k)]:9.1f} {NS_PER_US / t['T'][str(k)]:8.2f}" for k in KS))
    print("# launch-row taps, path elements (cell, pin, route ns, arc ns; first = clk-to-q, last = setup):")
    for t in tt:
        if "elements" in t:
            print(f"#  X{t['col']} {t['dir']} L{t['L']} {t['D']:.1f}: " +
                  " ".join(f"{e[0]}.{e[1]} {e[2]:.1f}+{e[3]:.1f}" for e in t["elements"]))
    for name, r in rr.items():
        print(f"# ring {name}: {r['stages']} stages, trip {r['trip_ns']:.1f} ns (route {r['route_ns']:.1f} + LUT "
              f"{r['lut_ns']:.1f}), period {r['period_ns']:.1f} ns = {r['f_mhz']:.3f} MHz; " +
              ", ".join(f"{k} {v['n']} ({v['route_ns']:.1f} ns)" for k, v in r["classes"].items()))
    print(f"# control flops without EN (every clk): {' '.join(dz.every_ctrl)}")
    for k in (0.0, 1.0):
        (per, wp), (mp, wm), (hs, wh) = dz.other_paths2(k, True)
        print(f"# non-probe paths k={k}: single-clk slowest {per:.1f} ns ({NS_PER_US / per:.2f} MHz) {wp}")
        print(f"#   {BAUD_DIV}-clk slowest {mp * BAUD_DIV:.1f} ns = {mp:.1f} ns per clk ({NS_PER_US / mp:.2f} MHz) {wm}")
        print(f"#   min hold slack {hs:.2f} ns {wh}")
    if a.json:
        pj = {"taps": tt, "rings": rr}
        if VARIANT != VARIANTS[0]:
            pj["variant"] = VARIANT
        json.dump(pj, open(a.json, "w"), indent=1)


if __name__ == "__main__":
    main()
