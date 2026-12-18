#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""loopsw_model.py <design_out.json> <.FABulous dir> <clk map json> [--json predict.json]: model timing of loopsw_test
on the routed design (tt3v30 pips + BEL arcs, physical LUT pins; skew_test/tools/skew_model.py's Design).
  taps     per ruler and tap k: D = tog clk-to-q -> chain nodes 0..k -> sticky k setup, ideal clock;
           T(c) = D - c * (clk[sticky tile] - clk[tog tile]) for clock-ripple scale c = 0 / 1; f = 1000 / T MHz.
           A tap fails above f: the sweep finds each tap's onset clock.
  control  all other paths (the chain nodes left out): slowest single-clk path, slowest BAUD_DIV-clk path (from a flop
           with an enable, rtl/loopsw_ctrl.sv "Timing classes") and smallest hold slack, for c = 0 / 1. The sweep is
           only valid below the control Fmax."""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skew_test" / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pico"))   # loopsw_map (shared with the Pico)
import skew_model as sm  # noqa: E402
from loopsw_map import NTAP, RULERS  # noqa: E402

RIPPLE = (0.0, 1.0)
SLOW_Q = ("rst", "u.rst")       # quasi-static: changes only with the rst_n pin, held >= 2 BAUD_DIV clk
NS_PER_US = 1000.0
sm.CHAIN_RE = re.compile(r"^ruler\.\w+_n\d+_l$")


def taps(dz):
    out = {}
    for name, *_ in RULERS:
        tog = f"ruler.{name}_tog_l"
        rows = []
        for k in range(NTAP):
            s = f"ruler.{name}_s{k}_l"
            d, port = dz.path(tog, s, True, None)
            dclk = dz.clk.get(dz.tile(s), 0.0) - dz.clk.get(dz.tile(tog), 0.0)
            rows.append({"tap": k, "D": round(d, 2), "dclk": round(dclk, 3),
                         "T": {str(c): round(d - c * dclk, 2) for c in RIPPLE}})
        out[name] = rows
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("routed", type=Path)
    ap.add_argument("model", type=Path)
    ap.add_argument("clk", type=Path)
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    pips, bels = sm.load_model(a.model)
    dz = sm.Design(a.routed, pips, bels, json.load(open(a.clk)))
    # multi-clk (BAUD_DIV): paths from flops with an enable and from the reset flop (loopsw_ctrl.sv "Timing classes")
    dz.fast_ff = {cn for cn, c in dz.cells.items() if c["connections"].get("Q") and cn not in dz.tick_ff
                  and dz.label(cn) not in SLOW_Q}
    dz.tick_ff |= {cn for cn in dz.cells if dz.label(cn) in SLOW_Q}
    tt = taps(dz)
    print("# loopsw_test model (tt3v30, physical LUT pins). D = ideal-clock path ns; T(c) = fail period ns with the clock "
          "ripple scaled by c; f MHz")
    print("ruler tap      D   dclk " + " ".join(f"  T(c={c})  f(c={c})" for c in RIPPLE))
    for name, rows in tt.items():
        for r in rows:
            print(f"{name:5} {r['tap']:3} {r['D']:6.1f} {r['dclk']:6.2f} " +
                  " ".join(f"{r['T'][str(c)]:9.1f} {NS_PER_US / r['T'][str(c)]:8.2f}" for c in RIPPLE))
    ctrl = {}
    for c in RIPPLE:
        (per, wp), (mp, wm), (hs, wh) = dz.other_paths(c, True)
        f = min(NS_PER_US / per, NS_PER_US / mp if mp else float("inf"))
        ctrl[str(c)] = {"T": round(per, 2), "T_multi": round(mp * sm.BAUD_DIV, 2), "f": round(f, 3),
                        "hold": round(hs, 2)}
        print(f"# control c={c}: Fmax {f:.2f} MHz; single-clk slowest {per:.1f} ns ({NS_PER_US / per:.2f} MHz) {wp}")
        print(f"#   {sm.BAUD_DIV}-clk slowest {mp * sm.BAUD_DIV:.1f} ns ({NS_PER_US / mp:.2f} MHz) {wm}")
        print(f"#   min hold slack {hs:.2f} ns {wh}")
    if a.json:
        json.dump({"taps": tt, "control": ctrl}, open(a.json, "w"), indent=1)


if __name__ == "__main__":
    main()
