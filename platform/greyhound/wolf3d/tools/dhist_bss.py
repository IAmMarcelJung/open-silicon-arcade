#!/usr/bin/env python3
"""dhist_bss.py DIR [N]: hottest 16 B PSRAM granules of a dhist_variant.sh run with the symbols inside each
(small statics next to each other; dhist.py names a granule by one neighbour only)."""
import collections
import subprocess
import sys

GRAN = 16
d = sys.argv[1]
n = int(sys.argv[2]) if len(sys.argv) > 2 else 12
syms = collections.defaultdict(list)
out = subprocess.run(["riscv-none-elf-nm", "-n", "-S", f"{d}/wolf3d.elf"], capture_output=True, text=True).stdout
for line in out.split("\n"):
    p = line.split()
    if len(p) == 4:
        a, size = int(p[0], 16), int(p[1], 16)
        for g in range(a // GRAN, (a + max(size, 1) - 1) // GRAN + 1):
            if size <= 64:
                syms[g].append(p[3])
agg, total = collections.Counter(), 0
for line in open(f"{d}/dhist.txt"):
    if line[0] == "#":
        continue
    f = line.split()
    c = int(f[4])
    agg[int(f[1], 16) // GRAN] += c
    total += c
for g, c in agg.most_common(n):
    print(f"{g * GRAN:08x} {100 * c / total:5.2f}%  {' '.join(syms.get(g, ['(array / heap)']))}")
