#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""check.py --sets <out.hex>: write the content sets (pico/loopsw_sets.py, one line of 32 hex words each) for the
testbench and print their count. check.py <tb log>: check a sim/tb_loopsw.sv log (format there):
frames intact and in sequence, power-up contents read back, every write read back bit-exact with the write count,
probe edges = the loop's (every bit steps once per T_LOOP in the testbench model; BD_REG = 1: once per clk) on the right
pad per psel, the scope copies (SCOPE = 1) = their probes, no other nc pad driven, the inject wave through the probe LUT
on the still sets, pads high-Z with pen = 0, stickies clean except the fault window (near taps 5..11, far tap 3),
contents unchanged by a reset."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "pico"))
import loopsw_decode as ld  # noqa: E402
import loopsw_map as lm  # noqa: E402
import loopsw_sets as ls  # noqa: E402

T_CLK, T_LOOP, N_CNT = 100.0, 37.0, 2000      # = tb_loopsw.sv
FAULT_STK = [0xFE0, 0x008]                    # near taps 5..11, far tap 3
EDGE_TOL = 2
BIT_OF = {"BD0": 0, "BD1": 1, "BD3": 2}       # state bit of each BD
PROBES = (("BD0", "BD1"), ("BD0", "BD3"))     # pads a, b per psel


def rates(g, step):
    """rises per ns of each state bit on the cycle g reaches (every bit steps together each step ns)"""
    s, seen = 0, []
    while s not in seen:
        seen.append(s)
        s = g[s]
    cyc = seen[seen.index(s):]
    out = {}
    for b, k in BIT_OF.items():
        v = [x >> k & 1 for x in cyc]
        out[b] = sum(1 for i in range(len(v)) if v[i] and not v[i - 1]) / (len(cyc) * step)
    return out


def main():
    if sys.argv[1] == "--sets":
        with open(sys.argv[2], "w") as fh:
            for _, g, dec, _ in ls.SETS:
                fh.write(" ".join("%x" % w for w in ls.words(g, dec)) + "\n")
        print(len(ls.SETS))
        return 0
    errs, frames, probes, inj, z, mem = [], [], {}, {}, [], None
    scope, bd_reg = 0, 0
    p = ld.Parser()
    for line in open(sys.argv[1]):
        f = line.split()
        if f[0] == "S":
            scope, bd_reg = int(f[1]), int(f[2])
        elif f[0] == "M":
            mem = [int(c, 16) for c in f[1]]
        elif f[0] == "F":
            for kind, v in p.feed(bytes.fromhex(f[2])):
                if kind == "frame":
                    frames.append((f[1], v))
                else:
                    errs.append(f"frame {len(frames)} ({f[1]}): {kind}")
        elif f[0] == "P":
            a, b, a2, b2, nz = (int(x) for x in f[3:8])
            probes[int(f[1]), int(f[2])] = (a, b)
            if nz:
                errs.append(f"set {f[1]} psel {f[2]}: {nz} nc pads driven")
            if scope and (a2, b2) != (a, b):
                errs.append(f"set {f[1]} psel {f[2]}: scope copies {a2} {b2}, probes {a} {b}")
        elif f[0] == "I":
            inj[int(f[1])] = tuple(int(x) for x in f[2:5])
        elif f[0] == "Z":
            z.append((f[1], all(x == "1" for x in f[2:6])))
    for (la, a), (lb, b) in zip(frames, frames[1:]):
        if b["seq"] != (a["seq"] + 1) & ld.BYTE_MASK and lb != "after_reset":
            errs.append(f"seq {a['seq']} -> {b['seq']} ({la} -> {lb})")
    pw = [v for la, v in frames if la == "powerup"]
    if not pw or pw[0]["ram"] != mem:
        errs.append("power-up contents not read back")
    want = None
    for s, (name, g, dec, _) in enumerate(ls.SETS):
        want = ls.words(g, dec)
        fs = [v for la, v in frames if la == f"set{s}"]
        if not fs or fs[-1]["ram"] != want or fs[-1]["wcnt"] != (s + 1) % ld.WCNT_MOD or fs[-1]["pen"]:
            errs.append(f"set {name}: read back / write count / pen wrong")
        r = rates(g, T_CLK if bd_reg else T_LOOP)
        for psel, pads in enumerate(PROBES):
            got = probes.get((s, psel))
            exp = tuple(round(r[b] * N_CNT * T_CLK) for b in pads)
            if got is None or any(abs(x - e) > EDGE_TOL for x, e in zip(got, exp)):
                errs.append(f"set {name} psel {psel}: probe edges {got}, want {exp}")
        if not any(r.values()):
            a, b, n = inj[s]
            if abs(a - n) > EDGE_TOL or abs(b - n) > EDGE_TOL:
                errs.append(f"set {name}: inject {n} edges, probes {a} {b}")
    bad_z = [la for la, ok in z if not ok]
    if bad_z or len(z) != len(ls.SETS) + 1:
        errs.append(f"pads not high-Z with pen = 0: {bad_z}")
    hits = 0
    for la, v in frames:
        if v["seq"] == ld.SEQ_STALE:
            continue
        if la in ("fault", "clean") and v["stk"] == FAULT_STK:
            hits += 1
        elif any(v["stk"]):
            errs.append(f"{la} seq {v['seq']}: stickies {v['stk']}")
    if hits != 1:
        errs.append(f"fault window seen {hits} times, want 1")
    ar = [v for la, v in frames if la == "after_reset"]
    if not ar or ar[-1]["ram"] != want:
        errs.append("contents changed by the reset")
    print(("CHECK PASS" if not errs else "CHECK FAIL: " + "; ".join(errs)) +
          f" (SCOPE {scope} BD_REG {bd_reg}: {len(frames)} frames, {len(probes)} probe counts, {lm.NTAP} taps per ruler)")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
