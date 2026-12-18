#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""sram_bels.py <fab_root in> <clk map json> <fab_root out> [--derate K]: SRAM-aware placer timing on top of a
clk_bels.py root. Every GF_SRAM_512x8 BEL gets a Clock and SetupHold arcs on CEN / GWEN / A* / D* / WEN* (liberty
setup, baked like clk_bels.py: + C - clk(tile)); the fabric model has none, so the SRAM input border was untimed (gf180
chip 1: the I$ CEN path limited Doom). No ClkToOut on Q: SRAM-sourced paths are multi-cycle in the Doom RTL (I$ decode
cycle) and would be over-constrained. Needs a CLK port on the SRAM cells (sram_clk.py). Other files are symlinked.

Sign-off margins (rule: the model is never optimistic). TIMING_DERATE multiplies EVERY path class (core, pads,
SRAM border); SRAM_DERATE multiplies the SRAM border classes on top of it. The placer sees SRAM_DERATE as extra setup
T_REF_NS * (1 - 1 / K) on the SRAM inputs, exact at T_REF_NS; TIMING_DERATE scales all arcs alike, which does not
change what the placer optimises, so it is applied in the sign-off only. --derate 1 = no extra SRAM setup."""
import argparse
import json
from pathlib import Path

T_SU_SRAM = 1.2        # ns, liberty sram512x8 tt_025C_3v30 max setup (A 1.17, GWEN 1.20, CEN 0.83, D 0.73, WEN 0)
T_HOLD_SRAM = 0.0
TIMING_DERATE = 1.03   # all paths x this in sign-off: chip 1 board points 2026-12-09 need >= 1.029 for +1 % margin
#                        (binding: the doom_dec core path 180.6 ns vs its 125/23 = 184 ns fail)
SRAM_DERATE = 1.0      # SRAM border x this on top: with TIMING_DERATE no board point needs more (worst: a fetch path >= 0.994)
T_REF_NS = 192.0       # 125 MHz / 24, the Doom clock on chip 1: the placer's extra setup is exact at this period
SRAM = "GF_SRAM_512x8"
IN_PREFIX = ("CEN", "GWEN", "A", "D", "WEN")
BEL = ".FABulous/bel.v3.txt"


def extra_setup(derate):
    """setup added on the SRAM inputs so that path x derate <= T_REF_NS <=> path + extra <= T_REF_NS."""
    return T_REF_NS * (1.0 - 1.0 / derate)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src", type=Path)
    ap.add_argument("cmap")
    ap.add_argument("dst", type=Path)
    ap.add_argument("--derate", type=float, default=SRAM_DERATE)
    a = ap.parse_args()
    src, dst = a.src, a.dst
    clk = json.load(open(a.cmap))
    C = max(clk.values())
    extra = extra_setup(a.derate)
    dst.mkdir(parents=True, exist_ok=True)
    for p in src.rglob("*"):
        rel = p.relative_to(src)
        if p.is_dir() or str(rel) == BEL:
            continue
        q = dst / rel
        q.parent.mkdir(parents=True, exist_ok=True)
        if not q.exists():
            q.symlink_to(p.resolve())
    out, tile, typ, pins, n = [], None, None, [], 0
    for line in open(src / BEL):
        f = line.rstrip("\n").split(",")
        if f[0] == "BelBegin":
            tile, typ, pins = f[1], f[3], []
        elif f[0] == "I" and typ == SRAM:
            pins.append(f[1])
        elif f[0] == "BelEnd" and typ == SRAM:
            su = T_SU_SRAM + C - clk.get(tile, 0.0) + extra
            out.append("Clock,CLK")
            for p in pins:
                if p.startswith(IN_PREFIX):
                    out.append(f"SetupHold,{p},CLK,{su:.3f},{T_HOLD_SRAM:.3f}")
                    n += 1
        out.append(",".join(f))
    (dst / BEL).parent.mkdir(parents=True, exist_ok=True)
    (dst / BEL).write_text("\n".join(out) + "\n")
    print(f"{dst / BEL}: {n} SRAM SetupHold arcs (setup {T_SU_SRAM} + {C:.3f} - clk(tile) + derate {a.derate} "
          f"-> {extra:.3f})")


if __name__ == "__main__":
    main()
