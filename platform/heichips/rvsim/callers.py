#!/usr/bin/env python3
"""Calls per frame by caller from rvsim -C <file> output (<file>.callers) + the ELF."""
import bisect, collections, subprocess, sys
elf, path = sys.argv[1], sys.argv[2]
nm = sys.argv[3] if len(sys.argv) > 3 else "riscv-none-elf-nm"
syms = sorted((int(p[0], 16), p[2]) for p in (l.split() for l in subprocess.run(
    [nm, "-n", elf], capture_output=True, text=True).stdout.splitlines()) if len(p) == 3 and p[1] in "tTwW")
addrs = [a for a, _ in syms]
lines = open(path).read().splitlines()
hits = int(lines[0].split()[-1].rstrip(")"))
agg = collections.defaultdict(collections.Counter)
for l in lines[1:]:
    n, ra, c = l.split()
    agg[n][syms[bisect.bisect_right(addrs, int(ra, 16)) - 1][1]] += int(c)
for n, cnt in sorted(agg.items(), key=lambda kv: -sum(kv[1].values())):
    print(f"{n}: {sum(cnt.values()) / hits:.0f}/frame;", ", ".join(f"{f} {c / hits:.0f}" for f, c in cnt.most_common(8)))
