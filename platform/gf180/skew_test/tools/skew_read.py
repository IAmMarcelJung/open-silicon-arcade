#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""skew_read.py <pico log> <package predict.json> [--clk tools/clk_tt3v30.json] [--clk-out <json>]
Reads a skew_run sweep (README.md "Reading the result"):
1. fail period per tap and pad length: T = 1000 / f between the last clean clock and the first failing one (ns);
   'solid' = first clock where every window failed.
2. fit over all taps: T = s * D - k * dclk  (D, dclk from predict.json: model path at ideal clock, clock(capture) -
   clock(launch) of the computed ripple). s = silicon / model path speed, k = measured ripple / computed ripple.
   With an offset too: T = a + s * D - k * dclk (a = per-chain constant the model misses).
3. mean row increment per chain direction (interior rows). Note: for any path inside the fabric only (hop north - clock
   step) and (hop south + clock step) are observable, so a clock step and a north / south route asymmetry the model
   lacks cannot be told apart; k is the clock step given the model's north / south pip delays.
4. per column, model-light: clock step between rows y-1 and y from the up / down chains (the launch-row ends are
   biased by the launch row's own tap path),
   step = ((T_dn(y) - T_dn(y-1)) - (T_up(y-1) - T_up(y)) - s * (same of the model D)) / 2; the path delays cancel
   except for the model's up / down route difference. Cumulative = clock arrival relative to Y12.
--clk-out: the computed clock map scaled by the fitted k (same format as clk_tt3v30.json)."""
import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _d in (HERE.parent / "pico", HERE, Path.cwd()):   # repo layout first; a flat copy also works
    if (_d / "skew_decode.py").exists():
        sys.path.insert(0, str(_d))
        break
import skew_decode as sd  # noqa: E402

NS_PER_MHZ = 1000.0
CLK_JSON = "clk_tt3v30.json"
NEW_RUNNER = "first frame after each reset dropped"   # newer runners drop the stale frame seq 0
OLD_THR_PSEL0 = 2       # old logs: frame seq 0 (psel 0) may be stale -> a psel-0 tap fails only with >= 2 windows
OLD_SKIP = 1            # old logs: the first clock holds the stickies' state after configuration
HDR = re.compile(r"^f ([\d.]+) MHz sys (\d+)/(\d+) frames (\d+)/(\d+) crc (\d+) junk (\d+)")
ROW = re.compile(r"^\s+p(\d) w(\d+) (.*)$")
N_PSEL = 2


def parse(log):
    """-> steps [(f_MHz, frames, crc, {psel: (nwin, counts[TAPS])})], new_runner"""
    steps, new = [], False
    for line in open(log):
        new |= NEW_RUNNER in line
        m = HDR.match(line)
        if m:
            steps.append((float(m.group(1)), int(m.group(4)), int(m.group(6)), {}))
            continue
        m = ROW.match(line)
        if m and steps:
            cnt = []
            for grp in m.group(3).split()[1::2]:
                cnt += [0 if ch == "." else (10 if ch == "+" else int(ch)) for ch in grp]
            steps[-1][3][int(m.group(1))] = (int(m.group(2)), cnt)
    return sorted(steps), new


def onsets(steps, thr=None):
    """(tap index, psel) -> dict(T, f_pass, f_fail, T_solid) ; T None if no clean->fail edge was seen.
    A tap fails at a clock when >= thr[psel] windows failed (default 1)."""
    thr = thr or {}
    out = {}
    for ps in range(N_PSEL):
        th = thr.get(ps, 1)
        for i in range(sd.N_STK):
            f_pass = f_fail = f_solid = None
            for f, _, _, per in steps:
                if ps not in per:
                    continue
                nw, cnt = per[ps]
                if cnt[i] < th and f_fail is None:
                    f_pass = f
                elif cnt[i] >= th and f_fail is None:
                    f_fail = f
                if cnt[i] >= nw and f_solid is None and f_fail is not None:
                    f_solid = f
            t = None
            if f_pass is not None and f_fail is not None:
                t = 2 * NS_PER_MHZ / (f_pass + f_fail)
            out[(i, ps)] = {"T": t, "f_pass": f_pass, "f_fail": f_fail,
                            "T_solid": NS_PER_MHZ / f_solid if f_solid else None}
    return out


def lsq(a, b):
    """least squares a x = b (normal equations, small n)"""
    n = len(a[0])
    m = [[sum(r[i] * r[j] for r in a) for j in range(n)] + [sum(r[i] * y for r, y in zip(a, b))] for i in range(n)]
    for i in range(n):
        piv = max(range(i, n), key=lambda r: abs(m[r][i]))
        m[i], m[piv] = m[piv], m[i]
        for r in range(n):
            if r != i:
                fct = m[r][i] / m[i][i]
                m[r] = [x - fct * y for x, y in zip(m[r], m[i])]
    x = [m[i][n] / m[i][i] for i in range(n)]
    rms = (sum((sum(c * v for c, v in zip(r, x)) - y) ** 2 for r, y in zip(a, b)) / len(b)) ** 0.5
    return x, rms


def fit3(rows):
    """least squares T = a + s * D - k * dclk -> (a, s, k, rms); a = per-path constant the model misses"""
    (a, s, k), rms = lsq([(1.0, d, -c) for d, c, t in rows], [t for d, c, t in rows])
    return a, s, k, rms


def fit(rows):
    """least squares T = s * D - k * dclk -> (s, k, rms)"""
    a11 = sum(d * d for d, c, t in rows)
    a12 = sum(-d * c for d, c, t in rows)
    a22 = sum(c * c for d, c, t in rows)
    b1 = sum(d * t for d, c, t in rows)
    b2 = sum(-c * t for d, c, t in rows)
    det = a11 * a22 - a12 * a12
    s = (b1 * a22 - b2 * a12) / det
    k = (a11 * b2 - a12 * b1) / det
    rms = (sum((s * d - k * c - t) ** 2 for d, c, t in rows) / len(rows)) ** 0.5
    return s, k, rms


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log", type=Path)
    ap.add_argument("predict", type=Path)
    ap.add_argument("--clk", type=Path, default=Path(__file__).resolve().parent / "clk_tt3v30.json")
    ap.add_argument("--clk-out", type=Path)
    ap.add_argument("--old", action="store_true", help="treat the log as from the old runner (stale frame kept)")
    a = ap.parse_args()
    if not a.clk.exists():
        a.clk = next((d / CLK_JSON for d in (HERE, Path.cwd()) if (d / CLK_JSON).exists()), a.clk)
    steps, new = parse(a.log)
    old = a.old or not new
    if old:
        steps = steps[OLD_SKIP:]
        print(f"old runner log: first clock skipped, psel-0 taps fail at >= {OLD_THR_PSEL0} windows (stale frame seq 0)")
    pred = {(p["col"], p["dir"], p["row"], p["psel"]): p for p in json.load(open(a.predict))}
    clk = json.load(open(a.clk))
    bad = [f for f, fr, crc, _ in steps if fr == 0 or crc]
    print(f"{len(steps)} clocks {steps[0][0]:.3f} .. {steps[-1][0]:.3f} MHz; steps with no frames or CRC errors: "
          f"{len(bad)}" + (f" (from {min(bad):.3f} MHz)" if bad else ""))
    on = onsets(steps, {0: OLD_THR_PSEL0} if old else None)
    rows, table = [], []
    for (i, ps), o in sorted(on.items(), key=lambda x: (x[0][1], x[0][0])):
        c, d, y = sd.TAPS[i]
        p = pred[(c, d, y, ps)]
        table.append((c, d, y, ps, o, p))
        if o["T"] is not None:
            rows.append((p["D"], p["dclk"], o["T"]))
    print("\ntap          psel  T_meas  T_solid |  model T(k=0)  T(k=0.3)  T(k=1)")
    for c, d, y, ps, o, p in table:
        tm = f"{o['T']:7.1f}" if o["T"] else "    -  "
        ts = f"{o['T_solid']:7.1f}" if o["T_solid"] else "    -  "
        print(f"X{c} {d} Y{y:<2}    {ps}  {tm}  {ts} |  {p['T']['0.0']:9.1f} {p['T']['0.3']:9.1f} {p['T']['1.0']:7.1f}")
    if len(rows) < 3:
        print("\ntoo few fail clocks for a fit")
        return
    s, k, rms = fit(rows)
    print(f"\nFIT (all taps, {len(rows)} points): s = {s:.4f} (silicon / model path delay), k = {k:.3f} "
          f"(clock ripple / computed ripple), rms {rms:.2f} ns")
    for c in sd.COLS:
        rc = [(p["D"], p["dclk"], o["T"]) for cc, d, y, ps, o, p in table if cc == c and o["T"] is not None]
        if len(rc) >= 3:
            sc, kc, rc_ = fit(rc)
            print(f"  X{c}: s = {sc:.4f}, k = {kc:.3f}, rms {rc_:.2f} ns ({len(rc)} points)")
    if len(rows) >= 4:
        a3, s3, k3, r3 = fit3(rows)
        print(f"FIT with offset: T = a + s * D - k * dclk: a = {a3:.1f} ns, s = {s3:.4f}, k = {k3:.3f}, rms {r3:.2f} ns")
        for c in sd.COLS:
            rc = [(p["D"], p["dclk"], o["T"]) for cc, d, y, ps, o, p in table if cc == c and o["T"] is not None]
            if len(rc) >= 4:
                ac, sc, kc, rc_ = fit3(rc)
                print(f"  X{c}: a = {ac:.1f}, s = {sc:.4f}, k = {kc:.3f}, rms {rc_:.2f} ns")
    print("\nmean increment per row, interior rows (no launch row), measured / model D [ns]: up chain = hop north - clock"
          " step, down chain = hop south + clock step (only these two are observable for any in-fabric path)")
    for c in sd.COLS:
        cells = []
        for d, rng in (("up", range(1, sd.N_ROWS - 1)), ("dn", range(3, sd.N_ROWS + 1))):
            prev = (lambda y: y + 1) if d == "up" else (lambda y: y - 1)
            m, md = [], []
            for ps in range(N_PSEL):
                for y in rng:
                    t1, t0 = on[(sd.TAPS.index((c, d, y)), ps)]["T"], on[(sd.TAPS.index((c, d, prev(y))), ps)]["T"]
                    if t1 is not None and t0 is not None:
                        m.append(t1 - t0)
                        md.append(pred[(c, d, y, ps)]["D"] - pred[(c, d, prev(y), ps)]["D"])
            cells.append(f"{d} {sum(m) / len(m):5.2f} / {sum(md) / len(md):5.2f}" if m else f"{d} -")
        print(f"  X{c}: " + "   ".join(cells))
    print("\nper-row clock step c(y-1) - c(y) [ns] from up/down chains (model: computed ripple), per column, mean of psel")
    print("rows      " + " ".join(f"   X{c}  " for c in sd.COLS) + "  model")
    meas = {}
    for c in sd.COLS:
        for y in range(2, sd.N_ROWS + 1):
            v = []
            for ps in range(N_PSEL):
                g = lambda d, yy: on[(sd.TAPS.index((c, d, yy)), ps)]["T"]   # noqa: E731
                pd = lambda d, yy: pred[(c, d, yy, ps)]["D"]                 # noqa: E731
                if None in (g("up", y - 1), g("up", y), g("dn", y), g("dn", y - 1)):
                    continue
                i_up, i_dn = g("up", y - 1) - g("up", y), g("dn", y) - g("dn", y - 1)
                m_up, m_dn = pd("up", y - 1) - pd("up", y), pd("dn", y) - pd("dn", y - 1)
                v.append(((i_dn - i_up) - s * (m_dn - m_up)) / 2)
            meas[(c, y)] = sum(v) / len(v) if v else None
    for y in range(sd.N_ROWS, 1, -1):
        cells = " ".join(f"{meas[(c, y)]:7.2f}" if meas[(c, y)] is not None else "     - " for c in sd.COLS)
        mc = clk[f"X{sd.COLS[0]}Y{y - 1}"] - clk[f"X{sd.COLS[0]}Y{y}"]
        print(f"Y{y}->Y{y - 1:<3}  {cells}  {mc:6.2f}")
    print("cumulative c(Y1) - c(Y12): " + " ".join(
        f"X{c} {sum(meas[(c, y)] for y in range(2, sd.N_ROWS + 1)):.2f}"
        if all(meas[(c, y)] is not None for y in range(2, sd.N_ROWS + 1)) else f"X{c} -" for c in sd.COLS)
        + f"  (model {clk['X3Y1'] - clk['X3Y12']:.2f})")
    if a.clk_out:
        json.dump({t: round(v * k, 3) for t, v in clk.items()}, open(a.clk_out, "w"), indent=0, sort_keys=True)
        print(f"wrote {a.clk_out}: computed clock map x k = {k:.3f}")


if __name__ == "__main__":
    main()
