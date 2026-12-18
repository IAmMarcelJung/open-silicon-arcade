#!/usr/bin/env python3
"""fn_causes.py DIR [DIR2] [--top N]: % of all cycles per function and cause (fetch, xip_miss, psram, sram)
from a profile_variant.sh run (DIR/prof_raw.txt + DIR/wolf3d.elf); with DIR2, its column follows (delta view)."""
import bisect
import collections
import subprocess
import sys

CAUSES = ("total", "fetch", "xip_miss", "psram", "sram")


def load(d):
    syms = []
    out = subprocess.run(["riscv-none-elf-nm", "-S", f"{d}/wolf3d.elf"], capture_output=True, text=True).stdout
    for line in out.split("\n"):
        p = line.split()
        if len(p) == 4 and p[2] in "tTwW":
            syms.append((int(p[0], 16), int(p[1], 16), p[3]))
    syms.sort()
    starts = [s[0] for s in syms]
    agg = collections.defaultdict(lambda: [0] * len(CAUSES))
    total = 0
    for line in open(f"{d}/prof_raw.txt"):
        if line[0] == "#":
            continue
        f = line.split()
        a = int(f[0], 16)
        v = list(map(int, f[1:1 + len(CAUSES)]))
        i = bisect.bisect_right(starts, a) - 1
        name = syms[i][2] if i >= 0 and a < syms[i][0] + syms[i][1] else "?"
        for k, x in enumerate(v):
            agg[name][k] += x
        total += v[0]
    return agg, total


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    top = int(sys.argv[sys.argv.index("--top") + 1]) if "--top" in sys.argv else 20
    args = [a for a in args if not a.isdigit()]
    runs = [load(d) for d in args]
    ref_total = runs[0][1]
    names = sorted(runs[0][0], key=lambda n: -runs[0][0][n][0])[:top]
    print("function".ljust(36) + "".join(f"{c:>9}" for c in CAUSES) + "   (% of the first run's cycles)")
    for n in names:
        for agg, _ in runs:
            v = agg.get(n, [0] * len(CAUSES))
            print(n[:35].ljust(36) + "".join(f"{100 * x / ref_total:9.2f}" for x in v))


if __name__ == "__main__":
    main()
