#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""loopsw_read.py <run log> <predict.json> [--json out.json]: read a pico/loopsw_run.py log.
1. Loop: per content set the measured rising edges/s of BD0, BD1, BD3 against the model (predict.json "loop"), and
   whether the write read back bit-exact; the power-up contents and their edges.
2. Victim: per sweep phase (OFF1, ON, OFF2), ruler and tap the fail period: the shortest period of the sweep plus the
   fail fraction integrated over the period cells above it (a sharp threshold gives it exactly). Then per tap
   ON - OFF (OFF = mean of OFF1 and OFF2) and the drift OFF2 - OFF1, both also relative to the tap's period (the clock
   steps are relative too, 0.25 %). Per ruler the mean relative ON - OFF. The loop disturbs the near ruler if its mean
   differs from the far ruler's (which carries any common drift) by more than LIMIT_X standard errors of the
   difference (from the spread over the taps, at least the median clock step / sqrt(taps))."""
import argparse
import json
import math
import re
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pico"))   # loopsw_map (shared with the Pico)
from loopsw_map import NTAP, RULERS  # noqa: E402

BITS = ("BD0", "BD1", "BD3")
PHASES = ("OFF1", "ON", "OFF2")
LIMIT_X = 3.0
PCT = 100.0
PAD_MIN_NS = 32.0          # the probe pad path drops shorter pulses (osc_test run 2): such rates may read low
NS_PER_S = 1e9
NS_PER_US = 1000.0
MHZ = 1e6
RE_SET = re.compile(r"^set (\S+): map \S+ fill B\d: write (\S+) \(read back (\S+)\); (.*)$")
RE_PWR = re.compile(r"^power-up: contents (\S+) \(map (\S+)\), writes \d+; (.*)$")
RE_RATE = re.compile(r"(BD\d) (\d+)/s")
RE_INJ = re.compile(r"^  inject (\S+) MHz \(psel 0\): (.*)$")
TAP_CHARS = ".123456789"    # = pico/loopsw_run.py: windows failing per clock
FAIL_HALF = 0.5             # alias: a cell below this under a fully failing one (shorter period)
RE_STEP = re.compile(r"^(OFF1|ON|OFF2) f (\S+) MHz .* frames (\d+)/(\d+) crc (\d+) junk (\d+) rb (\d+) (.*)$")
RE_END = re.compile(r"^sweep (\S+) end: contents (.*)$")


def parse(path):
    out = {"sets": {}, "inject": [], "steps": {p: [] for p in PHASES}, "end": {}, "powerup": None}
    for line in open(path):
        line = line.rstrip("\n")
        if m := RE_PWR.match(line):
            out["powerup"] = {"words": m[1], "map": m[2], "rate": {b: int(v) for b, v in RE_RATE.findall(m[3])}}
        elif m := RE_SET.match(line):
            out["sets"][m[1]] = {"write": m[2], "read": m[3], "rate": {b: int(v) for b, v in RE_RATE.findall(m[4])}}
        elif m := RE_INJ.match(line):
            out["inject"].append((float(m[1]), m[2]))
        elif m := RE_STEP.match(line):
            taps = dict(zip(m[8].split()[::2], m[8].split()[1::2]))
            out["steps"][m[1]].append({"f": float(m[2]) * MHZ, "frames": int(m[3]), "wins": int(m[4]),
                                       "bad": int(m[5]) + int(m[7]), "taps": taps})
        elif m := RE_END.match(line):
            out["end"][m[1]] = m[2]
    return out


def fail_frac(ch, frames):
    """failing share of the frames of one cell. The count saturates at the last TAP_CHARS digit: logs from before
    the runner capped frames at `wins` can show more frames than that; a saturated count is taken as all failing"""
    c = TAP_CHARS.index(ch)
    return 1.0 if c == len(TAP_CHARS) - 1 and frames > c else c / frames


def onsets(steps, ruler):
    """per tap: fail period (ns) = T_min + sum of fail fraction x period cell over the sweep (exact for a sharp
    threshold, uses every window near a noisy one); None if the tap is clean at T_min, fails at T_max, or passes
    again at shorter periods (alias: the chain is 2 or more clock periods long there, see README "Board result")"""
    st_ok = [(NS_PER_US * MHZ / s["f"], s) for s in steps if s["frames"]]
    st_ok.sort(key=lambda x: x[0])                 # period rising
    out = []
    if len(st_ok) < 2:
        return [None] * NTAP
    ts = [t for t, _ in st_ok]
    for k in range(NTAP):
        p = [fail_frac(s["taps"].get(ruler, "." * NTAP)[k], s["frames"]) for _, s in st_ok]
        if p[0] < 1 or p[-1] > 0 or min(p[:max(i for i, x in enumerate(p) if x >= 1) + 1]) < FAIL_HALF:
            out.append(None)
            continue
        th = ts[0]
        for i in range(1, len(ts) - 1):
            th += min(p[i], 1.0) * (ts[i + 1] - ts[i - 1]) / 2
        out.append(th + p[0] * (ts[1] - ts[0]) / 2)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log", type=Path)
    ap.add_argument("predict", type=Path)
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    lg, pr = parse(a.log), json.load(open(a.predict))
    res = {"loop": {}, "victim": {}}

    print("== loop: rising edges/s, measured / model (tt3v30) ==")
    if lg["powerup"]:
        p = lg["powerup"]
        print(f"power-up contents {p['words']} map {p['map']}: " + " ".join(f"{b} {p['rate'].get(b, 0) / MHZ:.2f}M"
                                                                         for b in BITS))
    print("set          write  " + "  ".join(f"{b:>18}" for b in BITS))
    for name, s in lg["sets"].items():
        model = pr["loop"].get(name, [{}])[0].get("rise_per_s", {})
        cols = []
        for b in BITS:
            m, x = model.get(b, 0.0), s["rate"].get(b, 0)
            pad = "?" if m and NS_PER_S / (2 * m) < PAD_MIN_NS else " "
            cols.append(f"{x / MHZ:6.2f}M/{m / MHZ:5.2f}M " +
                        (f"x{x / m:4.2f}{pad}" if m else ("   -  " if not x else " LEAK ")))
        print(f"{name:12} {s['write']:5}  " + "  ".join(cols))
        res["loop"][name] = {"write": s["write"], "rate": s["rate"], "model": model}
    print(f"? = model pulse < {PAD_MIN_NS:.0f} ns: the probe pad may drop pulses, the rate may read low")
    for hz, txt in lg["inject"]:
        print(f"inject {hz:.4f} MHz: {txt}")

    print("== victim: onset fail period per tap (ns); ON - OFF, drift OFF2 - OFF1 ==")
    steps = lg["steps"]
    fs = sorted(s["f"] for s in steps["OFF1"])
    step_rel = st.median(b / a - 1 for a, b in zip(fs, fs[1:])) if len(fs) > 1 else 0.0
    summary = {}
    for r, *_ in RULERS:
        on = {p: onsets(steps[p], r) for p in PHASES}
        model = [t["T"]["0.0"] for t in pr["taps"][r]]
        d_on, d_drift = [], []
        print(f"{r}: tap  model   OFF1     ON   OFF2   ON-OFF  drift")
        for k in range(NTAP):
            v = [on[p][k] for p in PHASES]
            line = f"{r:5} {k:3} {model[k]:6.1f} " + " ".join(f"{x:6.1f}" if x else "     -" for x in v)
            if all(v):
                off = (v[0] + v[2]) / 2
                d_on.append((v[1] - off) / off)
                d_drift.append((v[2] - v[0]) / off)
                line += f" {v[1] - off:7.2f} {v[2] - v[0]:6.2f}  ({d_on[-1] * PCT:+.2f} %)"
            print(line)
        if len(d_on) > 1:
            summary[r] = {"n": len(d_on), "on_off": st.mean(d_on), "sd": st.stdev(d_on),
                          "drift": max(abs(x) for x in d_drift)}
            print(f"{r}: {len(d_on)} taps, mean ON-OFF {summary[r]['on_off'] * PCT:+.3f} % (sd "
                  f"{summary[r]['sd'] * PCT:.3f} %), max |drift| {summary[r]['drift'] * PCT:.3f} %, clock step "
                  f"{step_rel * PCT:.3f} %")
        res["victim"][r] = {"onset": on, "model": model}
    bad = {p: sum(s["bad"] for s in steps[p]) for p in PHASES}
    print("bad frames (crc + read-back mismatch) per phase: " + " ".join(f"{p} {n}" for p, n in bad.items()) +
          "; contents after each phase: " + ", ".join(f"{p} {e}" for p, e in lg["end"].items()))
    near, far = (summary.get(r[0]) for r in RULERS[:2])
    if near and far:
        se = max(math.sqrt(near["sd"] ** 2 / near["n"] + far["sd"] ** 2 / far["n"]),
                 step_rel / math.sqrt(min(near["n"], far["n"])))
        diff = near["on_off"] - far["on_off"]
        verdict = "DISTURBED" if abs(diff) > LIMIT_X * se else "no effect"
        print(f"VERDICT near - far ON-OFF = {diff * PCT:+.3f} % of the tap period, limit {LIMIT_X * se * PCT:.3f} % "
              f"({LIMIT_X:g} standard errors): {verdict}")
        res["verdict"] = {"diff_rel": diff, "limit_rel": LIMIT_X * se, "verdict": verdict}
    res["summary"] = summary
    if a.json:
        json.dump(res, open(a.json, "w"), indent=1)


if __name__ == "__main__":
    main()
