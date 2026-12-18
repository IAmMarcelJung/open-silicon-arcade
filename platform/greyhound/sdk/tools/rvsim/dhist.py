#!/usr/bin/env python3
"""dhist.py — PSRAM data-access histogram (rvsim -D) by data object and by code.

Data objects: static symbols (nm), else Doom zone blocks walked in the end-of-run PSRAM image
(dhist.txt.psram + rvsim -V window image dhist.txt.fdata.<base> via `mainzone`), named by the pointer variable holding the block (vertexes, ...)
or, for lumpcache owners, the lump name. Code: function of the accessing pc.
  dhist.py emu/dhist.txt doom.elf [--nm riscv-none-elf-nm] [--top 25] [--json out.json]
"""
import argparse
import bisect
import collections
import glob
import json
import struct
import subprocess

PSRAM_BASE = 0x20000000
WORD = 4
# Doom z_zone.c: memzone_t {int size; memblock_t blocklist; memblock_t *rover}
# memblock_t {int size; void **user; int tag; int id; memblock_t *next, *prev}
ZONE_BLOCKLIST_OFS = 4
BLOCK_HDR = 24
BLOCK_NEXT_OFS = 16
ZONE_ID = 0x1D4A11
ZONE_USER_ANON = 2          # Z_Malloc without owner
ZONE_MAX_BLOCKS = 1 << 20
LUMPINFO_SIZE = 16           # w_wad.h lumpinfo_t {char name[8]; int handle, position, size}
LUMP_NAME_LEN = 8
TAGS = {1: "static", 2: "sound", 3: "music", 4: "dave", 50: "level", 51: "levspec", 100: "purgelevel",
        101: "cache"}
TOP_FUNCS = 5
PTR_ARRAY_MAX = 64           # bytes: data objects scanned for pointers


def symbols(nm, elf):
    """functions and data objects with sizes, plus {name: addr} of every symbol."""
    funcs, data, addr = [], [], {}
    for line in subprocess.run([nm, "-S", "--defined-only", elf], check=True, capture_output=True,
                               text=True).stdout.splitlines():
        f = line.split()
        if len(f) == 3:
            addr[f[2]] = int(f[0], 16)
        if len(f) != 4:
            continue
        a, size, t, name = int(f[0], 16), int(f[1], 16), f[2], f[3]
        addr[name] = a
        (funcs if t in "tTwW" else data).append((a, a + size, name))
    funcs.sort()
    data.sort()
    return funcs, data, addr


def lookup(table, starts, a):
    i = bisect.bisect_right(starts, a) - 1
    if i >= 0 and a < table[i][1]:
        return table[i]
    return None


class Psram:
    """End-of-run data memory: SoC PSRAM image + optional fabric data window images."""
    def __init__(self, path):
        self.regions = [(PSRAM_BASE, open(path, "rb").read())]
        for w in glob.glob(path[:-len(".psram")] + ".fdata.*"):
            self.regions.append((int(w.rsplit(".", 1)[1], 16), open(w, "rb").read()))

    def region(self, a):
        for base, b in self.regions:
            if base <= a < base + len(b) - WORD:
                return base, b
        return None, None

    def has(self, a):
        return self.region(a)[0] is not None

    def u32(self, a):
        base, b = self.region(a)
        return struct.unpack_from("<I", b, a - base)[0]

    def name(self, a):
        base, b = self.region(a)
        raw = b[a - base:a - base + LUMP_NAME_LEN] if b else b""
        return raw.split(b"\0")[0].decode("ascii", "replace")


def pointers(ps, data):
    """{pointer value: name} from small word-aligned data objects (vars and short arrays like screens[])."""
    ptr = {}
    for a, e, n in data:
        if e - a > PTR_ARRAY_MAX or (e - a) % WORD or not ps.has(a):
            continue
        for k in range(0, e - a, WORD):
            ptr.setdefault(ps.u32(a + k), n if e - a == WORD else f"{n}[{k // WORD}]")
    return ptr


def zone_blocks(ps, data, ptr):
    """[(start, end, label)] of zone blocks, or [] if the zone can't be walked."""
    sym = {n: a for a, _, n in data}
    if "mainzone" not in sym:
        return []
    zone = ps.u32(sym["mainzone"])
    head = zone + ZONE_BLOCKLIST_OFS
    if not ps.has(head):
        return []
    pvals = sorted(ptr)
    val = lambda n: ps.u32(sym[n]) if n in sym else 0
    lumpcache, lumpinfo, numlumps = val("lumpcache"), val("lumpinfo"), val("numlumps")
    raw = []
    blk = ps.u32(head + BLOCK_NEXT_OFS)
    for _ in range(ZONE_MAX_BLOCKS):
        if blk == head or not ps.has(blk):
            break
        raw.append((blk, *(ps.u32(blk + k * WORD) for k in range(4))))
        blk = ps.u32(blk + BLOCK_NEXT_OFS)

    def holder(lo, hi):  # pointer variable pointing into [lo, hi): exact start first (aligned copies)
        if lo in ptr:
            return ptr[lo]
        i = bisect.bisect_left(pvals, lo)
        return ptr[pvals[i]] if i < len(pvals) and pvals[i] < hi else None

    named = {}  # block start -> owner name (pass 1: blocks held by variables)
    for b, size, user, tag, zid in raw:
        h = holder(b + BLOCK_HDR, b + size)
        if h:
            named[b] = h
    starts = [r[0] for r in raw]
    out = []
    for b, size, user, tag, zid in raw:
        if user == 0:
            out.append((b, b + size, "zone free"))
            continue
        owner = named.get(b)
        if not owner and lumpcache <= user < lumpcache + numlumps * WORD and lumpinfo:
            owner = "lump " + ps.name(lumpinfo + (user - lumpcache) // WORD * LUMPINFO_SIZE)
        elif not owner and user != ZONE_USER_ANON:
            i = bisect.bisect_right(starts, user) - 1   # owner slot inside another block: X[k]
            if i >= 0 and user < raw[i][0] + raw[i][1] and raw[i][0] in named:
                arr, k = named[raw[i][0]], (user - raw[i][0] - BLOCK_HDR) // WORD
                owner = f"{arr}[{k}]"
                if arr == "texturecomposite" and "textures" in sym:   # texture_t: name[8] first
                    t = ps.u32(val("textures") + k * WORD)
                    if ps.has(t):
                        owner = f"texture {ps.name(t)}"
            else:
                owner = f"user@{user:08x}"
        label = f"zone {TAGS.get(tag, tag)} {owner or 'anon'}" + ("" if zid == ZONE_ID else " (bad id)")
        out.append((b, b + size, label))
    return out


def heap_label(ptr, hvals, a):
    """malloc heap: nearest pointer value at or below a (= its block start)."""
    i = bisect.bisect_right(hvals, a) - 1
    return f"heap {ptr[hvals[i]]}" if i >= 0 else "heap ?"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dhist")
    ap.add_argument("elf")
    ap.add_argument("--nm", default="riscv-none-elf-nm")
    ap.add_argument("--top", type=int, default=25)
    ap.add_argument("--json")
    a = ap.parse_args()
    funcs, data, saddr = symbols(a.nm, a.elf)
    fstarts = [x[0] for x in funcs]
    ps = Psram(a.dhist + ".psram")
    pdata = [d for d in data if ps.has(d[0])]
    dstarts = [x[0] for x in pdata]
    ptr = pointers(ps, data)
    zones = zone_blocks(ps, data, ptr)
    zstarts = [x[0] for x in zones]
    heap_lo = saddr.get("__heap_start", saddr.get("end"))
    hvals = sorted(v for v in ptr if heap_lo is not None and heap_lo <= v and ps.has(v))

    obj = collections.defaultdict(lambda: [0, 0, 0])
    rng = collections.defaultdict(set)   # label -> {[lo, hi)} of symbols / zone blocks (fast-RAM picks)
    by_obj_fn = collections.defaultdict(lambda: collections.Counter())
    by_fn = collections.defaultdict(lambda: [0, 0, 0])
    total = [0, 0, 0]
    with open(a.dhist) as f:
        for line in f:
            if line.startswith("#"):
                continue
            pc, addr, rd, wr, cyc = line.split()
            pc, addr, rd, wr, cyc = int(pc, 16), int(addr, 16), int(rd), int(wr), int(cyc)
            d = lookup(pdata, dstarts, addr) or lookup(zones, zstarts, addr)
            if d:
                label = d[2]
                rng[label].add(d[:2])
            elif heap_lo is not None and addr >= heap_lo:
                label = heap_label(ptr, hvals, addr)
            else:
                label = "?"
            fn = lookup(funcs, fstarts, pc)
            fname = fn[2] if fn else f"pc {pc:08x}"
            for acc in (obj[label], by_fn[fname], total):
                acc[0] += rd
                acc[1] += wr
                acc[2] += cyc
            by_obj_fn[label][fname] += cyc

    print(f"dhist: {a.dhist}: PSRAM {total[0]} reads, {total[1]} writes, {total[2]} cycles; "
          f"zone blocks walked: {len(zones)}")
    print(f"{'object':40} {'cyc%':>6} {'reads':>10} {'writes':>10}  top functions (cycle share)")
    rows = sorted(obj.items(), key=lambda kv: -kv[1][2])
    for label, (rd, wr, cyc) in rows[:a.top]:
        fns = ", ".join(f"{n} {100 * c / cyc:.0f}%" for n, c in by_obj_fn[label].most_common(TOP_FUNCS))
        print(f"{label[:40]:40} {100 * cyc / total[2]:6.2f} {rd:10} {wr:10}  {fns}")
    print(f"\n{'function':40} {'cyc%':>6} {'reads':>10} {'writes':>10}")
    for name, (rd, wr, cyc) in sorted(by_fn.items(), key=lambda kv: -kv[1][2])[:a.top]:
        print(f"{name[:40]:40} {100 * cyc / total[2]:6.2f} {rd:10} {wr:10}")
    if a.json:
        with open(a.json, "w") as f:
            json.dump({"total": total, "objects": {k: {"reads": v[0], "writes": v[1], "cycles": v[2],
                                                       "ranges": sorted(rng.get(k, ())),
                                                       "functions": dict(by_obj_fn[k].most_common())}
                                                   for k, v in obj.items()},
                       "functions": {k: {"reads": v[0], "writes": v[1], "cycles": v[2]} for k, v in by_fn.items()}},
                      f, indent=1)


if __name__ == "__main__":
    main()
