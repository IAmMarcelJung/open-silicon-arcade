#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""skew2_read.py <pico log> <package predict.json> [--ring-margin R] [--taps]
Reads a skew2_run sweep (README.md "Reading the result"):
1. fail period per tap and window mode: T = 1000 / f between the last clean clock and the onset (ns). Onset = the
   first failing clock after which the tap fails at >= ONSET_FRAC of the clocks within ONSET_SPAN (at least
   ONSET_MIN_CLOCKS clocks). Clocks where every tap of the chain failed (whole-chain band: launch / clock event, not
   path timing) are left out of that chain's onset search and listed; earlier single fails are counted as glitches.
2. per mode group, fit T = a + s * D - k * dclk over its taps (D, dclk: predict.json, the model at the tap's pad
   length L): a = constant the model misses, s = silicon / model path speed, k = clock ripple / computed ripple.
3. joint fit over every tap measurement (all-chain modes aL0..aL3, single-chain modes s*, ring-on modes aR*):
     T = a + s * D - k * dclk + p * L + d_single * [single] + d_ring * [ring on]   (+ t * n_term)
   p = per pad stage beyond the model (pad stages are in the launch tile), d_single = single chain vs all chains
   toggling (switching activity), d_ring = ring running vs not, t = per route segment through a terminal tile.
   Constant vs pad count: a per L with s, k of the joint fit; per-stage step T(L+1) - T(L) measured / model.
   Constant vs activity: T(single) - T(aL3) per chain.
4. rings: f = edges / (w * ACC_CLKS) * f_clk over the clocks with f_clk >= R * f (default R 2.5: no aliasing) and
   within RING_OUTLIER of the median, per
   ring and activity (quiet = chains held, all = chains toggling); silicon / model period, quiet -> all change.
5. v2b twins (aL0n, aL3n: the controls of the mode before, no change at the window start): per base / twin pair, the
   clocks where whole chains failed in the base only, the twin only, or both. Band in the base only = an event at the
   window start (mode change: pad select, ring stop); in both = the static setting at that clock.
The mode table follows predict.json's "variant" (none = v2); a log of the other variant is refused.
RESULT lines (key=value) at the end for scripts (sim/pico_mock.py)."""
import argparse
import json
import re
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _d in (HERE.parent / "pico", HERE, Path.cwd()):   # repo layout first; a flat copy also works
    if (_d / "skew2_decode.py").exists():
        sys.path.insert(0, str(_d))
        break
sys.path.insert(0, str(HERE.parents[1] / "skew_test" / "tools"))
import skew2_decode as sd  # noqa: E402
from skew_read import lsq  # noqa: E402   (v1 reader: least squares, normal equations)

NS_PER_MHZ = 1000.0
RING_MARGIN = 2.5         # f_clk >= margin x f_ring: every ring half period spans > 1 clk with room for jitter
RING_EST_TOP = 0.5        # first ring estimate from the top half of the clock range
RING_MIN_CLOCKS = 3
RING_OUTLIER = 0.05       # counts off the median by more are dropped (edge counter fails at the top clocks)
ONSET_SPAN = 0.05         # onset check window: clocks in [f, f x (1 + span)]
ONSET_FRAC = 0.5          # ... at least this fraction of them fail
ONSET_MIN_CLOCKS = 4      # ... and the window holds at least this many clocks (else the next ones: top of a range)
CFG = re.compile(r"^config done: .* modes \((v2b?)\)")
HDR = re.compile(r"^f ([\d.]+) MHz sys (\d+)/(\d+) frames (\d+)/(\d+) crc (\d+) junk (\d+)")
MODE = re.compile(r"^\s+m(\d+) (\S+) w(\d+) n(\d+)(.*)$")
GRP = re.compile(r"X(\d)([ud]) ([._+\d]{%d})" % sd.N_ROWS)
DIR = {"u": "up", "d": "dn"}
L_SINGLE = 3
L_RING = 3
TWIN_SUFFIX = "n"


def log_variant(log):
    """variant named in the runner's config line (None: older log without it = v2)"""
    for line in open(log):
        m = CFG.match(line)
        if m:
            return m.group(1)
    return None


def parse(log):
    """-> steps sorted by f: [(f_MHz, frames, crc, {mode: (w, n, {(col, dir): {row: count}})})]"""
    steps = []
    for line in open(log):
        m = HDR.match(line)
        if m:
            steps.append((float(m.group(1)), int(m.group(4)), int(m.group(6)), {}))
            continue
        m = MODE.match(line)
        if m and steps:
            grp = {}
            for c, d, s in GRP.findall(m.group(5)):
                grp[(int(c), DIR[d])] = {y + 1: (0 if ch == "." else 10 if ch == "+" else int(ch))
                                         for y, ch in enumerate(s) if ch != "_"}
            steps[-1][3][int(m.group(1))] = (int(m.group(3)), int(m.group(4)), grp)
    return sorted(steps, key=lambda x: x[0])


def whole_chain(per, m, c, d):
    """every tap of the chain failed at this clock: a launch / clock event, not path timing"""
    return all(per[m][2][(c, d)].values())


def tap_series(steps, m, c, d, y, keep_whole=False):
    """[(f, failing windows)] of one tap in mode m, ascending clock (without whole-chain clocks unless keep_whole)"""
    return [(f, per[m][2][(c, d)][y]) for f, _, _, per in steps if m in per and (c, d) in per[m][2]
            and (keep_whole or not whole_chain(per, m, c, d))]


def onset_of(ser):
    """index of the onset in ser (None: no stable fail)"""
    for i, (f, n) in enumerate(ser):
        if not n:
            continue
        win = [x for g, x in ser[i:] if g <= f * (1 + ONSET_SPAN)]
        win = win if len(win) >= ONSET_MIN_CLOCKS else [x for _, x in ser[i:i + ONSET_MIN_CLOCKS]]
        if len(win) < ONSET_MIN_CLOCKS:
            return None
        if sum(1 for x in win if x) >= ONSET_FRAC * len(win):
            return i
    return None


def onsets(steps):
    """(mode, col, dir, row) -> T ns (None: no clean -> onset edge); a tap fails at a clock if any window failed"""
    out = {}
    for m in range(sd.N_MODES):
        for c, d in sd.CHAINS:
            for y in sd.TAP_ROWS[d]:
                ser = tap_series(steps, m, c, d, y)
                if not ser:
                    continue
                i = onset_of(ser)
                f_fail = ser[i][0] if i is not None else None
                f_pass = next((f for f, n in reversed(ser[:i]) if not n), None) if i is not None else ser[-1][0]
                out[(m, c, d, y)] = 2 * NS_PER_MHZ / (f_pass + f_fail) if f_pass and f_fail else None
    return out


def glitches(steps):
    """per mode: (single-tap fails below the tap's onset, clocks where a whole chain failed)"""
    out = {}
    for m in range(sd.N_MODES):
        nt, chain_clk = 0, set()
        for c, d in sd.CHAINS:
            for y in sd.TAP_ROWS[d]:
                ser = tap_series(steps, m, c, d, y)
                i = onset_of(ser)
                for f, n in ser[:len(ser) if i is None else i]:
                    if n:
                        nt += 1
            chain_clk |= {f for f, _, _, per in steps if m in per and (c, d) in per[m][2] and whole_chain(per, m, c, d)}
        if nt:
            out[m] = (nt, sorted(chain_clk))
    return out


def whole_clocks(steps, m):
    """{f: chains (X<col><u|d>) of which every tap failed} in mode m"""
    out = {}
    for f, _, _, per in steps:
        if m not in per:
            continue
        cc = [f"X{c}{d[0]}" for c, d in sd.CHAINS if (c, d) in per[m][2] and whole_chain(per, m, c, d)]
        if cc:
            out[f] = cc
    return out


def twins(steps, res):
    """v2b: whole-chain clocks of each base mode vs its twin (no control change at the twin's window start)"""
    tags = [sd.MODES[m][0] for m in range(sd.N_MODES)]
    pairs = [(tags.index(t[:-1]), m) for m, t in enumerate(tags) if t.endswith(TWIN_SUFFIX) and t[:-1] in tags]
    if not pairs:
        return
    print("\nwindow-start event: whole-chain clocks in a base mode vs its twin (same controls, nothing changes at "
          "its start)")
    for mb, mt in pairs:
        wb, wt = whole_clocks(steps, mb), whole_clocks(steps, mt)
        both = sorted(set(wb) & set(wt))
        only_b = sorted(set(wb) - set(wt))
        only_t = sorted(set(wt) - set(wb))
        tb, tt = tags[mb], tags[mt]

        def fmt(fs, w):
            return ", ".join(f"{f:.4f} ({' '.join(w[f])})" for f in fs) or "-"
        print(f"  {tb} only: {fmt(only_b, wb)}")
        print(f"  {tt} only: {fmt(only_t, wt)}")
        print(f"  both {tb} + {tt}: {fmt(both, wb)}")
        res[f"twin_{tb}_base_only"] = float(len(only_b))
        res[f"twin_{tb}_twin_only"] = float(len(only_t))
        res[f"twin_{tb}_both"] = float(len(both))


def mode_info(m):
    tag, act, ring = sd.MODES[m]
    if tag.startswith("aL"):
        return "all", int(tag[2:].rstrip(TWIN_SUFFIX)), ring
    if tag.startswith("s"):
        return "single", L_SINGLE, ring
    return ("all" if act else "quiet"), L_RING, ring


def rows_for(on, pred, modes):
    """[(T, pred tap, mode)] of the measured taps in `modes`"""
    out = []
    for (m, c, d, y), t in on.items():
        if t is None or m not in modes:
            continue
        out.append((t, pred[(c, d, y, mode_info(m)[1])], m))
    return out


def fit_rows(rows, cols):
    """least squares T = sum(coef * col(row)) -> (coef list, rms)"""
    return lsq([[f(p, m) for f in cols.values()] for t, p, m in rows], [t for t, p, m in rows])


def ring_freqs(steps, ring, act, margin):
    """measured ring frequency (MHz) per usable clock: [(f_clk, f_ring)]"""
    ms = [m for m in range(sd.N_MODES) if sd.MODES[m][2] == ring and bool(sd.MODES[m][1]) == (act == "all")]
    pts = []
    for f, _, _, per in steps:
        for m in ms:
            if m in per and per[m][0]:
                w, n, _ = per[m]
                pts.append((f, n / (w * sd.ACC_CLKS) * f))
    if not pts:
        return [], None
    top = sorted(pts)[int(len(pts) * (1 - RING_EST_TOP)):]
    est = statistics.median(p[1] for p in top)
    for _ in range(3):                    # iterate: the usable clocks depend on the estimate
        use = [p for p in pts if p[0] >= margin * est and abs(p[1] / est - 1) <= RING_OUTLIER]
        if len(use) < RING_MIN_CLOCKS:
            return use, None
        est = statistics.median(p[1] for p in use)
    return use, est


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log", type=Path)
    ap.add_argument("predict", type=Path)
    ap.add_argument("--ring-margin", type=float, default=RING_MARGIN)
    ap.add_argument("--taps", action="store_true", help="print the per-tap table")
    a = ap.parse_args()
    pj = json.load(open(a.predict))
    var = pj.get("variant", sd.VARIANTS[0])
    lv = log_variant(a.log)
    if lv and lv != var:
        sys.exit(f"log is {lv}, predict.json is {var}: use the package of the bitstream the log ran")
    sd.set_variant(var)
    tagm = {sd.MODES[m][0]: m for m in range(sd.N_MODES)}
    pred = {(p["col"], p["dir"], p["row"], p["L"]): p for p in pj["taps"]}
    steps = parse(a.log)
    if not steps:
        print("no clocks in the log")
        return
    bad = [f for f, fr, crc, _ in steps if fr == 0 or crc]
    print(f"{len(steps)} clocks {steps[0][0]:.3f} .. {steps[-1][0]:.3f} MHz; steps with no frames or CRC errors: "
          f"{len(bad)}" + (f" (from {min(bad):.3f} MHz)" if bad else ""))
    on = onsets(steps)
    res = {}
    if a.taps:
        print("\ntap        " + " ".join(f"{sd.MODES[m][0]:>6}" for m in range(sd.N_MODES) if sd.MODES[m][1]) +
              " | model T(k=0) L0..L3")
        for c, d, y in sd.TAPS:
            cells = []
            for m in range(sd.N_MODES):
                if not sd.MODES[m][1]:
                    continue
                t = on.get((m, c, d, y))
                cells.append(f"{t:6.1f}" if t else "     -")
            print(f"X{c} {d} Y{y:<2} " + " ".join(cells) + " | " +
                  " ".join(f"{pred[(c, d, y, L)]['T']['0.0']:6.1f}" for L in range(4)))

    base = {"a": lambda p, m: 1.0, "s": lambda p, m: p["D"], "k": lambda p, m: -p["dclk"]}
    gl = glitches(steps)
    if gl:
        print("\nglitches (fails below the tap's onset): " + "; ".join(
            f"m{m} {sd.MODES[m][0]} {n}" + (f" (whole chain at {', '.join(f'{f:.3f}' for f in cc)} MHz)" if cc else "")
            for m, (n, cc) in gl.items()))
    print("\nper mode: T = a + s * D - k * dclk (taps with a clean -> onset edge)")
    for m in range(sd.N_MODES):
        if not sd.MODES[m][1]:
            continue
        r = rows_for(on, pred, [m])
        if len(r) >= 4:
            (a0, s0, k0), rms = fit_rows(r, base)
            print(f"  m{m:<2} {sd.MODES[m][0]:4}: a {a0:6.1f} ns  s {s0:.3f}  k {k0:5.2f}  rms {rms:5.2f}  ({len(r)} taps)")

    chain_modes = [m for m in range(sd.N_MODES) if sd.MODES[m][1]]
    rows = rows_for(on, pred, chain_modes)
    if len(rows) < 8:
        print("\ntoo few fail clocks for the joint fit")
    else:
        cols = dict(base)
        cols["p"] = lambda p, m: float(p["L"])
        cols["d_single"] = lambda p, m: 1.0 if mode_info(m)[0] == "single" else 0.0
        cols["d_ring"] = lambda p, m: 1.0 if mode_info(m)[2] else 0.0
        x, rms = fit_rows(rows, cols)
        jt = dict(zip(cols, x))
        print(f"\nJOINT FIT ({len(rows)} points, rms {rms:.2f} ns): " + ", ".join(f"{k} {v:.3f}" for k, v in jt.items()))
        res.update({f"joint_{k}": v for k, v in jt.items()})
        res["joint_rms"] = rms
        cols_t = dict(cols)
        cols_t["t"] = lambda p, m: float(p["n_term"])
        xt, rmst = fit_rows(rows, cols_t)
        jtt = dict(zip(cols_t, xt))
        print(f"  + terminal turnarounds (rms {rmst:.2f} ns): " + ", ".join(f"{k} {v:.3f}" for k, v in jtt.items()))
        res["term_t"] = jtt["t"]
        res["term_rms"] = rmst

        print("\nconstant vs pad length (s, k of the joint fit; all-chain modes): a(L) = mean(T - s*D + k*dclk)")
        for L in range(4):
            mL = [m for m in chain_modes if sd.MODES[m][0] == f"aL{L}"]
            rl = rows_for(on, pred, mL)
            if rl:
                v = statistics.mean(t - jt["s"] * p["D"] + jt["k"] * p["dclk"] for t, p, m in rl)
                res[f"aL{L}"] = v
                print(f"  L{L}: a {v:6.1f} ns ({len(rl)} taps)")
        print("pad step T(L+1) - T(L) per chain, mean over rows: measured / model D")
        for c, d in sd.CHAINS:
            cells = []
            for L in range(3):
                mv, dv = [], []
                for y in sd.TAP_ROWS[d]:
                    t0, t1 = on.get((tagm[f"aL{L}"], c, d, y)), on.get((tagm[f"aL{L + 1}"], c, d, y))
                    if t0 and t1:
                        mv.append(t1 - t0)
                        dv.append(pred[(c, d, y, L + 1)]["D"] - pred[(c, d, y, L)]["D"])
                cells.append(f"L{L}->{L + 1} {statistics.mean(mv):5.1f} / {statistics.mean(dv):5.1f}" if mv else
                             f"L{L}->{L + 1}   -")
            print(f"  X{c}{d[0]}: " + "   ".join(cells))
        print("activity: T(single) - T(aL3) per chain, mean over rows (negative = faster with one chain toggling)")
        dl = []
        for i, (c, d) in enumerate(sd.CHAINS):
            ms = next(m for m in range(sd.N_MODES) if sd.MODES[m][1] == (i,))
            m3 = tagm[f"aL{L_SINGLE}"]
            v = [on[(ms, c, d, y)] - on[(m3, c, d, y)] for y in sd.TAP_ROWS[d]
                 if on.get((ms, c, d, y)) and on.get((m3, c, d, y))]
            if v:
                dl += v
                print(f"  X{c}{d[0]}: {statistics.mean(v):6.1f} ns ({len(v)} taps)")
        if dl:
            res["act_single_minus_all"] = statistics.mean(dl)

    twins(steps, res)
    print(f"\nrings (counts at clocks >= {a.ring_margin} x f_ring, within {100 * RING_OUTLIER:.0f} % of the median; "
          "model: predict.json)")
    for ring, rm in pj["rings"].items():
        fr = {}
        for act in ("quiet", "all"):
            use, est = ring_freqs(steps, ring, act, a.ring_margin)
            if est is None:
                print(f"  {ring} {act:5}: too few usable clocks ({len(use)})")
                continue
            sp = statistics.pstdev([p[1] for p in use]) / est if len(use) > 1 else 0.0
            fr[act] = est
            print(f"  {ring} {act:5}: {est:.4f} MHz = period {NS_PER_MHZ / est:7.1f} ns (model {rm['period_ns']:.1f}, "
                  f"silicon/model {rm['f_mhz'] / est:.3f}); {len(use)} clocks, spread {100 * sp:.2f} %; per stage "
                  f"{NS_PER_MHZ / est / 2 / rm['stages']:.2f} ns (model {rm['trip_ns'] / rm['stages']:.2f})")
            res[f"ring{ring}_{act}_ratio"] = rm["f_mhz"] / est
        if len(fr) == 2:
            dr = fr["quiet"] / fr["all"] - 1
            res[f"ring{ring}_droop"] = dr
            print(f"  {ring}: period all / quiet - 1 = {100 * dr:+.2f} % (chains toggling slow the ring by this)")
    print()
    for k, v in res.items():
        print(f"RESULT {k}={v:.4f}")


if __name__ == "__main__":
    main()
