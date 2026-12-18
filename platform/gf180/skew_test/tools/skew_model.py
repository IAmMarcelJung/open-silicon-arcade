#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""skew_model.py <design_out.json> <.FABulous dir: pips.txt (int ps) + bel.v3.txt> <clk map json> [--json out]
Model prediction for every skew_test tap on the routed design (same placement and routing as the bitstream):
  D     = launch toggle clk-to-q + routing (pips) + LUT arcs + capture setup, ideal clock. LUT arcs from the PHYSICAL
          pin behind nextpnr's input permutation (closer to silicon than nextpnr's logical pin; D_log = nextpnr's view).
  T(k)  = D - k * (clk[capture tile] - clk[launch tile]): fail period with the clock ripple scaled by k
          (clk map: arrival of the fabric clock per tile, tt3v30, UserCLK -> UserCLKo ripple north from the bottom row;
          k = 0 ideal clock as nextpnr, k = 1 the computed ripple). f(k) = 1000 / T(k) MHz.
Per pad length (psel 0/1) by case analysis on the chain's length mux. Also, over all paths that avoid the chain nodes
(control, acc/shift/rst nets, sticky shift chain, local tap inputs), for k = 0 and 1: the slowest single-clk path, the
slowest BAUD_DIV-clk path (a path that starts or ends at a tick-enabled control flop = any flop with EN, except paths
from tick / tick_pre / bc / en_*: those flops change only on tick, and shift = tick & ..., see rtl/skew_ctrl.sv) and the smallest hold
slack. Lists the control flops without EN (must be rs, rst, rst_d, bc, tick_pre, tick, en_* only)."""
import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from skew_map import COLS, ROWS, N_PSEL  # noqa: E402

PS = 1000.0                       # pips.txt delays are integer ps
PERM_NS = 0.1                     # nextpnr fabulous LUT input permutation pseudo-pip
KS = (0.0, 0.3, 1.0)
NS_PER_US = 1000.0
LAUNCH = {"up": max(ROWS), "dn": min(ROWS)}
CAP = {"up": "eu", "dn": "ed"}
MUX_IN = ("I0", "I1")             # length mux data inputs for psel 0 / 1
CHAIN_RE = re.compile(r"_(up|dn)(_pad\d+)?_l$")
BAUD_DIV = 16                     # rtl/skew_ctrl.sv
FAST_NETS = re.compile(r"^(u\.)?(tick|tick_pre|bc|en_idx|en_crc|en_end)$")   # every-clk control flops whose paths stay single-clk


def load_model(d):
    pips = {}
    for line in open(d / "pips.txt"):
        if line[0] == "#" or not line.strip():
            continue
        f = line.rstrip("\n").split(",")
        pips[(f"{f[0]}/{f[1]}", f"{f[2]}/{f[3]}")] = float(f[4]) / PS
    bels, cur = {}, None
    for line in open(d / "bel.v3.txt"):
        f = line.rstrip("\n").split(",")
        if f[0] == "BelBegin":
            cur = {"pin": {}, "delay": [], "setup": [], "c2q": []}
            bels[f"{f[1]}/{f[2]}"] = cur
        elif cur is None:
            continue
        elif f[0] in ("I", "O"):
            cur["pin"][f[1]] = f[2].replace(".", "/", 1)
        elif f[0] == "Delay":
            cur["delay"].append((f[1], f[2], float(f[3]), f[4] if len(f) > 4 else ""))
        elif f[0] == "SetupHold":
            cur["setup"].append((f[1], float(f[3]), float(f[4]), f[5] if len(f) > 5 else ""))
        elif f[0] == "ClkToOut":
            cur["c2q"].append((f[1], float(f[3]), f[4] if len(f) > 4 else ""))
        elif f[0] == "BelEnd":
            cur = None
    return pips, bels


def cond_ok(cond, params):
    if not cond or "=" not in cond:
        return True
    for term in cond.split("&"):
        k, v = term.split("=")
        if int(str(params.get(k, "0")), 2) != int(v):
            return False
    return True


class Design:
    def __init__(self, routed, pips, bels, clk):
        d = json.load(open(routed))
        mod = next(v for v in d["modules"].values() if v.get("attributes", {}).get("top"))
        self.cells, nets = mod["cells"], mod["netnames"]
        self.clk = clk
        fast = {b for nn, n in nets.items() if FAST_NETS.match(nn) for b in n["bits"]}
        self.tick_ff = {cn for cn, c in self.cells.items() if c["connections"].get("EN")}
        self.fast_ff = {cn for cn, c in self.cells.items() if set(c["connections"].get("Q", [])) & fast}
        qnet = {n["bits"][0]: nn for nn, n in nets.items() if len(n["bits"]) == 1}
        self.qname = {b: nn for nn, n in nets.items() for b in n["bits"] if isinstance(b, int) and not nn.startswith("$")}
        self.every_ctrl = sorted(qnet.get(c["connections"]["Q"][0], cn) for cn, c in self.cells.items()
                                 if c["connections"].get("Q") and not cn.startswith("p.") and cn not in self.tick_ff)
        drv, sinks = {}, defaultdict(list)
        for cn, c in self.cells.items():
            for port, bits in c["connections"].items():
                for b in bits:
                    if isinstance(b, int):
                        if c["port_directions"].get(port) == "output":
                            drv[b] = (cn, port)
                        else:
                            sinks[b].append((cn, port))
        bitnet = {n["bits"][0]: nn for nn, n in nets.items()
                  if len(n["bits"]) == 1 and isinstance(n["bits"][0], int) and "ROUTING" in n.get("attributes", {})}
        self.bel = {cn: bels.get(c["attributes"].get("NEXTPNR_BEL", "")) for cn, c in self.cells.items()}
        self.edges = defaultdict(list)            # (cell, outport) -> [((cell, inport), ns)]
        self.phys = {}                            # (cell, logical LUT input) -> physical pin
        for b, (dc, dp) in drv.items():
            nn = bitnet.get(b)
            if nn is None:
                continue
            t = nets[nn]["attributes"]["ROUTING"].split(";")
            parent = {}
            for i in range(0, len(t) - 2, 3):
                w, p = t[i], t[i + 1]
                if not p:
                    continue
                if p.count("/") >= 3:
                    parent[w] = ("/".join(p.split("/")[:2]), PERM_NS)
                else:
                    tile, rest = p.split("/", 1)
                    s = f"{tile}/{rest.split('.', 1)[0]}"
                    parent[w] = (s, pips[(s, w)])
            for sc, sp in sinks[b]:
                be = self.bel[sc]
                if be is None:
                    continue
                tile, letter = self.cells[sc]["attributes"]["NEXTPNR_BEL"].split("/")
                w = next((x for x in (f"{tile}/{letter}_PERM_{sp}", be["pin"].get(sp)) if x and x in parent), None)
                if w is None:
                    continue
                if "_PERM_" in w:
                    self.phys[(sc, sp)] = parent[w][0].split("/")[1].split("_", 1)[1]
                s, x = 0.0, w
                while x in parent:
                    x, dd = parent[x]
                    s += dd
                self.edges[(dc, dp)].append(((sc, sp), s))

    def label(self, cn):
        """flop: its Q net name; else the cell name"""
        q = self.cells[cn]["connections"].get("Q") or self.cells[cn]["connections"].get("O") or [None]
        return self.qname.get(q[0], cn)

    def tile(self, cn):
        return self.cells[cn]["attributes"]["NEXTPNR_BEL"].split("/")[0]

    def pin(self, cn, port, phys):
        return self.phys.get((cn, port), port) if phys else port

    def arcs(self, cn, inport, phys, allow=None):
        """LUT/cell arcs from a logical input port: [(outport, ns)]"""
        be, params = self.bel[cn], self.cells[cn].get("parameters", {})
        if allow and cn in allow and inport != allow[cn]:
            return []
        p = self.pin(cn, inport, phys)
        return [(z, dl) for a, z, dl, cond in be["delay"] if a == p and cond_ok(cond, params)
                and z in self.cells[cn]["connections"]]

    def setup(self, cn, inport, phys):
        be, params = self.bel[cn], self.cells[cn].get("parameters", {})
        p = self.pin(cn, inport, phys)
        return next(((s, h) for a, s, h, cond in be["setup"] if a == p and cond_ok(cond, params)), None)

    def c2q(self, cn):
        be, params = self.bel[cn], self.cells[cn].get("parameters", {})
        return next((s for p, s, cond in be["c2q"] if cond_ok(cond, params)), None)

    def path(self, start, end_cell, phys, allow):
        """longest start-flop -> end_cell input path (ns, ideal clock) and its end port; DAG walk"""
        best = {}
        stack = [((start, "Q"), self.c2q(start))]
        res = (None, None)
        while stack:
            (cn, port), t = stack.pop()
            for (sc, sp), w in self.edges.get((cn, port), []):
                a = t + w
                if sc == end_cell:
                    su = self.setup(sc, sp, phys)
                    if su and (res[0] is None or a + su[0] > res[0]):
                        res = (a + su[0], sp)
                    continue
                if best.get((sc, sp), -1.0) >= a:
                    continue
                best[(sc, sp)] = a
                if self.setup(sc, sp, phys) is not None and self.c2q(sc) is not None:
                    continue                      # a flop: path ends there
                for z, dl in self.arcs(sc, sp, phys, allow):
                    stack.append(((sc, z), a + dl))
        return res

    def other_paths(self, k, phys):
        """slowest setup and smallest hold slack over all paths that do not go through a probe chain node"""
        chain = {cn for cn in self.cells if CHAIN_RE.search(cn)}
        worst, multi, hold = (0.0, None), (0.0, None), (float("inf"), None)
        for cn in self.cells:
            q = self.c2q(cn) if self.bel[cn] else None
            if q is None or "Q" not in self.cells[cn]["connections"]:
                continue
            cl = k * self.clk.get(self.tile(cn), 0.0)
            hi, lo = {}, {}
            stack = [((cn, "Q"), q, q, ())]
            while stack:
                (c, p), tmax, tmin, trail = stack.pop()
                for (sc, sp), w in self.edges.get((c, p), []):
                    if sc in chain:
                        continue
                    amax, amin = tmax + w, tmin + w
                    tr = trail + (f"{self.tile(sc)}:{sp}@{amax:.1f}",)
                    su = self.setup(sc, sp, phys) if self.c2q(sc) is not None else None
                    if su is not None:
                        cc = k * self.clk.get(self.tile(sc), 0.0)
                        per = amax + cl - cc + su[0]
                        name = f"{self.label(cn)} -> {self.label(sc)}.{sp} [{self.tile(cn)} {' '.join(tr)}]"
                        if (cn in self.tick_ff or sc in self.tick_ff) and cn not in self.fast_ff:
                            if per / BAUD_DIV > multi[0]:
                                multi = (per / BAUD_DIV, name)
                        elif per > worst[0]:
                            worst = (per, name)
                        sl = amin + cl - cc - su[1]      # hold value: data may change from th after the edge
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


def taps(dz):
    names = {cn.split(".")[-1]: cn for cn in dz.cells}
    out = []
    for c in COLS:
        for d in ("up", "dn"):
            yl = LAUNCH[d]
            start = names[f"c{c}y{yl}_tog_l"]
            mux = names[f"c{c}y{yl}_{d}_l"]
            for y in ROWS:
                end = names[f"c{c}y{y}_{CAP[d]}_l"]
                dclk = dz.clk[dz.tile(end)] - dz.clk[dz.tile(start)]
                for ps in range(N_PSEL):
                    allow = {mux: MUX_IN[ps]}
                    dp, port = dz.path(start, end, True, allow)
                    dl, _ = dz.path(start, end, False, allow)
                    out.append({"col": c, "dir": d, "row": y, "psel": ps, "D": round(dp, 2), "D_log": round(dl, 2),
                                "dclk": round(dclk, 2), "pin": dz.pin(end, port, True),
                                "T": {str(k): round(dp - k * dclk, 2) for k in KS}})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("routed", type=Path)
    ap.add_argument("model", type=Path)
    ap.add_argument("clk", type=Path)
    ap.add_argument("--json", type=Path, help="write the tap table as JSON (host decoder input)")
    a = ap.parse_args()
    pips, bels = load_model(a.model)
    dz = Design(a.routed, pips, bels, json.load(open(a.clk)))
    tt = taps(dz)
    print("# skew_test model prediction (tt3v30, physical LUT pins). T(k) = fail period ns, f = MHz;")
    print("# k = clock-ripple scale (0 = ideal clock as nextpnr, 1 = computed ripple), dclk = clk(capture) - clk(launch)")
    hdr = "col dir row psel  D_log      D   dclk " + " ".join(f"  T(k={k}) f(k={k})" for k in KS)
    print(hdr)
    for t in tt:
        print(f"X{t['col']:<2} {t['dir']:3} Y{t['row']:<2} {t['psel']:4} {t['D_log']:6.1f} {t['D']:6.1f} {t['dclk']:6.2f} " +
              " ".join(f"{t['T'][str(k)]:9.1f} {NS_PER_US / t['T'][str(k)]:8.2f}" for k in KS))
    print(f"# control flops without EN (every clk): {' '.join(dz.every_ctrl)}")
    for k in (0.0, 1.0):
        (per, wp), (mp, wm), (hs, wh) = dz.other_paths(k, True)
        print(f"# non-probe paths k={k}: single-clk slowest {per:.1f} ns ({NS_PER_US / per:.2f} MHz) {wp}")
        print(f"#   {BAUD_DIV}-clk slowest {mp * BAUD_DIV:.1f} ns = {mp:.1f} ns per clk ({NS_PER_US / mp:.2f} MHz) {wm}")
        print(f"#   min hold slack {hs:.2f} ns {wh}")
    if a.json:
        json.dump(tt, open(a.json, "w"), indent=1)


if __name__ == "__main__":
    main()
