#!/usr/bin/env python3
"""profile.py — group an rvsim -P profile (cycles per address) by function and by
Doom subsystem, with the split by cause (fetch, XIP miss, PSRAM, ...) per subsystem.

Usage: profile.py PROF.txt ELF [--nm riscv-none-elf-nm] [--top N] [--json OUT]
"""
import argparse
import bisect
import json
import subprocess
import sys

# Subsystem by function-name prefix; first match wins (LTO may inline callees into these).
CATEGORIES = (
    ("video out (CPU -> FPGA fb)", ("I_FinishUpdate", "clear_borders", "pick2", "fb_")),
    ("3D render: walls/sprites (columns)", ("R_DrawColumn", "R_DrawFuzzColumn", "R_DrawTranslatedColumn",
                                            "R_RenderMaskedSegRange", "R_DrawMasked", "R_DrawSprite",
                                            "R_DrawVisSprite", "R_DrawPSprite", "R_DrawPlayerSprites")),
    ("3D render: floors/ceilings (spans)", ("R_DrawSpan", "R_MapPlane", "R_MakeSpans", "R_DrawPlanes")),
    ("3D render: BSP/segs/setup", ("R_",)),
    ("2D draw: status bar/HUD/menus", ("V_", "ST_", "STlib_", "HU_", "HUlib_", "M_Drawer", "M_Write",
                                       "F_", "WI_", "AM_")),
    ("game logic", ("P_", "G_", "A_", "T_", "EV_", "D_", "TryRunTics", "NetUpdate", "M_Random",
                    "P_Random", "FixedMul", "FixedDiv")),
    ("zone/WAD/libc memory", ("Z_", "W_", "memcpy", "memset", "memmove", "_sbrk", "malloc", "_malloc",
                              "_read", "_lseek", "free", "_free")),
)
OTHER = "other"


def symbols(elf, nm):
    out = subprocess.run([nm, "-S", "--defined-only", elf], check=True, capture_output=True, text=True).stdout
    syms = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 4 and parts[2] in "tTwW":
            syms.append((int(parts[0], 16), int(parts[1], 16), parts[3]))
    syms.sort()
    return syms


def category(name):
    for cat, prefixes in CATEGORIES:
        if name.startswith(prefixes):
            return cat
    return OTHER


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("prof")
    ap.add_argument("elf")
    ap.add_argument("--nm", default="riscv-none-elf-nm")
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--json", help="write categories + top functions as JSON")
    ap.add_argument("--cause", help="also list the top functions by this cause (e.g. xip_miss, psram)")
    args = ap.parse_args()

    syms = symbols(args.elf, args.nm)
    starts = [s[0] for s in syms]
    per_fn = {}
    causes = []
    per_cat_cause = {}
    fn_cause, fn_size = {}, {}
    total = 0
    for line in open(args.prof):
        if line.startswith("#"):
            causes = line.split()[3:]
            continue
        fields = line.split()
        addr, cyc = int(fields[0], 16), int(fields[1])
        total += cyc
        i = bisect.bisect_right(starts, addr) - 1
        name = syms[i][2] if i >= 0 and addr < syms[i][0] + max(syms[i][1], 1) else "?%08X" % addr
        per_fn[name] = per_fn.get(name, 0) + cyc
        if causes and args.cause in causes:
            v = int(fields[2 + causes.index(args.cause)])
            fn_cause[name] = fn_cause.get(name, 0) + v
            fn_size[name] = syms[i][1] if i >= 0 else 0
        if causes:
            split = per_cat_cause.setdefault(category(name), [0] * len(causes))
            for k, v in enumerate(fields[2:]):
                split[k] += int(v)
    if not total:
        sys.exit("empty profile")

    per_cat = {}
    for name, cyc in per_fn.items():
        cat = category(name)
        per_cat[cat] = per_cat.get(cat, 0) + cyc
    cats = sorted(per_cat.items(), key=lambda kv: -kv[1])
    top = sorted(per_fn.items(), key=lambda kv: -kv[1])[:args.top]

    print("%-40s %6s" % ("subsystem", "cycles"))
    for cat, cyc in cats:
        print("%-40s %5.1f%%" % (cat, 100.0 * cyc / total))
    if causes:
        print("\n% of all cycles by cause")
        print("%-40s" % "subsystem" + "".join(" %10s" % c for c in causes))
        sums = [0] * len(causes)
        for cat, _ in cats:
            split = per_cat_cause.get(cat, [0] * len(causes))
            sums = [a + b for a, b in zip(sums, split)]
            print("%-40s" % cat + "".join(" %9.1f%%" % (100.0 * v / total) for v in split))
        print("%-40s" % "all" + "".join(" %9.1f%%" % (100.0 * v / total) for v in sums))
    print("\n%-40s %6s  %s" % ("function", "cycles", "subsystem"))
    for name, cyc in top:
        print("%-40s %5.1f%%  %s" % (name, 100.0 * cyc / total, category(name)))
    if fn_cause:
        cum = 0
        print("\n%-40s %6s %7s %8s" % ("function by " + args.cause, "cycles", "cum", "size B"))
        for name, v in sorted(fn_cause.items(), key=lambda kv: -kv[1])[:args.top]:
            cum += v
            print("%-40s %5.1f%% %6.1f%% %8d" % (name, 100.0 * v / total, 100.0 * cum / total, fn_size[name]))
    if args.json:
        with open(args.json, "w") as f:
            json.dump({"total_cycles": total,
                       "categories": [{"name": c, "pct": round(100.0 * v / total, 2),
                                       "causes": {k: round(100.0 * x / total, 2) for k, x in
                                                  zip(causes, per_cat_cause.get(c, []))}} for c, v in cats],
                       "functions": [{"name": n, "pct": round(100.0 * v / total, 2), "category": category(n)}
                                     for n, v in top]}, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
