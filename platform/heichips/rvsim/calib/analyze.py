#!/usr/bin/env python3
"""Per-instruction RTL cost from a tracer log: groups fetch-to-fetch cycles by mnemonic/features."""
import re, subprocess, sys
from collections import defaultdict

def disasm(elf):
    out = subprocess.run(["riscv-none-elf-objdump", "-d", "-M", "no-aliases,numeric", elf],
                         capture_output=True, text=True).stdout
    m = {}
    for line in out.splitlines():
        r = re.match(r"\s*([0-9a-f]+):\s+([0-9a-f]{8})\s+(\S+)\s*(.*)", line)
        if r:
            m[int(r.group(1), 16)] = (r.group(3), r.group(4), int(r.group(2), 16))
    return m

def main(elf, trace):
    ins = disasm(elf)
    ev = []
    for line in open(trace):
        p = line.split()
        ev.append((int(p[0]), p[1], int(p[2], 16), p[3] if len(p) > 3 else ""))
    fetch_idx = [i for i, e in enumerate(ev) if e[1] == "I"]
    groups = defaultdict(list)
    for k in range(len(fetch_idx) - 1):
        i, j = fetch_idx[k], fetch_idx[k + 1]
        t0, _, pc, _ = ev[i]
        t1, _, npc, _ = ev[j]
        mn, ops, word = ins.get(pc, ("?", "", 0))
        key = mn
        if mn.startswith("b"):
            key += " T" if npc != pc + 4 else " N"
        if mn in ("slli", "srli", "srai"):
            key += " sh=%d" % ((word >> 20) & 31)
        if mn in ("sll", "srl", "sra"):
            key += " (reg)"
        data = [(ev[x][0] - t0, ev[x][1], ev[x][2], ev[x][3]) for x in range(i + 1, j)]
        if data:
            d = data[0]
            region = "RAM" if d[2] >= 0x10000000 else ("IO" if d[2] >= 0x20000000 else "ROM")
            if d[2] >= 0x20000000: region = "IO"
            key += " %s %s be=%s +%d tail=%d" % (d[1], region, d[3], d[0], t1 - t0 - d[0])
        groups[key].append(t1 - t0)
    for k in sorted(groups):
        v = groups[k]
        print("%-46s n=%5d min=%3d max=%3d mean=%.1f" % (k, len(v), min(v), max(v), sum(v) / len(v)))

main(sys.argv[1], sys.argv[2])
