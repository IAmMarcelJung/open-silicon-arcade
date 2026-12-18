#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""loopsw_predict.py <loop.json> [--merge predict.json]: model prediction of the X4Y12 loop for every content set
(pico/loopsw_sets.py): event simulation of the block with tt3v30 delays (loop.json from tools/loopsw_fasm.py:
route BD -> B_ADR per address bit, read arc B_ADR -> BD), inertial (a new event on a wire cancels its pending one),
from every start state.
Per set: the cycle's period and the rising edges per second of BD0 (probe A), BD1 (probe B, psel 0) and BD3 (probe B,
psel 1). The board counts are lower bounds: the probe pad path drops pulses of about 32 ns and less (osc_test).
--reg (loopsw_top BD_REG = 1): port B read registered, the state steps once per clk (s -> g[s]); per set and start the
cycle length in clk and the rising edges per clk of each bit (key "loop_reg"), and the clock up to which one step
settles within a clk (slowest route + read arc; RegFile clk-to-q and setup not in loop.json: an upper bound)."""
import argparse
import heapq
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pico"))
import loopsw_sets as ls  # noqa: E402

BITS = ("BD0", "BD1", "BD3")
PINS = {"B_ADR0": "BD0", "B_ADR1": "BD1", "B_ADR3": "BD3", "B_ADR4": "BD0"}   # B_ADR2 = 0
ADR = {"B_ADR0": 0, "B_ADR1": 1, "B_ADR2": 2, "B_ADR3": 3, "B_ADR4": 4}
WORD_BIT = {"BD0": 0, "BD1": 1, "BD3": 3}
T_END = 20000.0                 # ns
T_SETTLE = 10000.0              # ns: rates over [T_SETTLE, T_END]
NS_PER_S = 1e9
NS_PER_US = 1e3


def simulate(ws, start, route, arc):
    """-> {bit: rising edges per second}, period ns (0 = still)"""
    bd = {b: start >> k & 1 for k, b in enumerate(BITS)}
    pin = {p: bd[b] for p, b in PINS.items()}
    pin["B_ADR2"] = 0
    q, seq, rises, last = [], 0, {b: [] for b in BITS}, {}

    def push(t, kind, x, v):
        nonlocal seq
        seq += 1
        last[x] = seq                   # inertial: only the newest event of a wire is applied
        heapq.heappush(q, (t, seq, kind, x, v))

    def read(t, p):
        a = sum(v << ADR[k] for k, v in pin.items())
        for b in BITS:
            push(t + arc[p][b], "bd", b, ws[a] >> WORD_BIT[b] & 1)
    for p in PINS:                  # start: the read of the start address is in flight
        read(0.0, p)
    while q:
        t, n, kind, x, v = heapq.heappop(q)
        if t > T_END:
            break
        if last[x] != n:
            continue
        if kind == "bd":
            if bd[x] == v:
                continue
            bd[x] = v
            if v and t >= T_SETTLE:
                rises[x].append(t)
            for p, b in PINS.items():
                if b == x:
                    push(t + route[p], "pin", p, v)
        else:
            if pin[x] == v:
                continue
            pin[x] = v
            read(t, x)
    rate = {b: (len(r) - 1) * NS_PER_S / (r[-1] - r[0]) if len(r) > 1 else 0.0 for b, r in rises.items()}
    per = [r[-1] - r[-2] for r in rises.values() if len(r) >= 2]
    return rate, max(per) if per else 0.0


def clocked(g, start):
    """-> cycle length in clk, {bit: rises per clk} of the cycle reached from start"""
    s, seen = start, []
    while s not in seen:
        seen.append(s)
        s = g[s]
    cyc = seen[seen.index(s):]
    rise = {}
    for b in BITS:
        k = BITS.index(b)
        v = [x >> k & 1 for x in cyc]
        rise[b] = sum(1 for i in range(len(v)) if v[i] and not v[i - 1]) / len(cyc)
    return len(cyc), rise


def main_reg(route, arc, merge):
    step = max(route[p] + arc[p][b] for p in PINS for b in BITS)
    print("# registered loop (BD_reg): one step per clk, s -> g[s]; per content set, grouped over the 8 start states")
    print(f"# slowest step (route + read arc) {step:.1f} ns: clean steps below {NS_PER_US / step:.2f} MHz (upper bound)")
    print("set          cycle clk   BD0 rise/clk   BD1 rise/clk   BD3 rise/clk   starts")
    out = {}
    for name, g, _, _ in ls.SETS:
        res = {}
        for s in range(ls.N_STATES):
            n, rise = clocked(g, s)
            res.setdefault((n,) + tuple(round(rise[b], 4) for b in BITS), []).append(s)
        out[name] = [{"cycle_clk": k[0], "rise_per_clk": dict(zip(BITS, k[1:])), "starts": v}
                     for k, v in sorted(res.items())]
        for k, v in sorted(res.items()):
            print(f"{name:12} {k[0]:9d} {k[1]:14.3f} {k[2]:14.3f} {k[3]:14.3f}   {' '.join(map(str, v))}")
    if merge:
        d = json.load(open(merge))
        d["loop_reg"] = {"step_ns": step, "sets": out}
        json.dump(d, open(merge, "w"), indent=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("loop", type=Path)
    ap.add_argument("--merge", type=Path, help="add the table as key 'loop' (--reg: 'loop_reg') to this JSON file")
    ap.add_argument("--reg", action="store_true", help="port B read registered: one step per clk")
    a = ap.parse_args()
    lj = json.load(open(a.loop))
    route = {p: lj["adr"][p]["ns"] for p in PINS}
    arc = lj["read_arc"]
    if a.reg:
        main_reg(route, arc, a.merge)
        return
    print("# loop model (tt3v30 route + read arc, inertial): per content set, grouped over the 8 start states")
    print("# route ns: " + " ".join(f"{p} {route[p]:.1f}" for p in PINS) + "; read arc ns B_ADRx -> BDx: " +
          " ".join(f"{p} {arc[p][PINS[p]]:.1f}" for p in PINS))
    print("set          period ns   BD0 M rise/s   BD1 M rise/s   BD3 M rise/s   starts")
    out = {}
    for name, g, dec, what in ls.SETS:
        ws = ls.words(g, dec)
        res = {}
        for s in range(ls.N_STATES):
            rate, per = simulate(ws, s, route, arc)
            key = (round(per, 1),) + tuple(round(rate[b] / 1e6, 1) for b in BITS)
            res.setdefault(key, []).append(s)
        out[name] = [{"period_ns": k[0], "rise_per_s": dict(zip(BITS, (x * 1e6 for x in k[1:]))), "starts": v}
                     for k, v in sorted(res.items())]
        for k, v in sorted(res.items()):
            print(f"{name:12} {k[0]:9.1f} {k[1]:14.2f} {k[2]:14.2f} {k[3]:14.2f}   {' '.join(map(str, v))}")
    if a.merge:
        d = json.load(open(a.merge))
        d["loop"] = out
        json.dump(d, open(a.merge, "w"), indent=1)


if __name__ == "__main__":
    main()
