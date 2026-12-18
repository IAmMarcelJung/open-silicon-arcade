#!/usr/bin/env python3
"""frames_cmp.py DIR_A DIR_B: compare fb hashes of two tools/frames.sh runs on the demo frames.
Key = demoptr: one demo command per frame, tics = DEMOTICS, so a key is the same game frame in every
build (as an offset from the run's start: the demo buffer's address moves). Frames are split into demo runs (key increasing); run k of A is compared with run k of B on
their common keys (title pages and other non-demo frames repeat a key and are skipped)."""
import sys


def runs(d):
    out, cur, prev = [], {}, None
    for line in open(f"{d}/frames.txt"):
        k, h = line.split()
        k = int(k)
        if not k:           # demoptr NULL: no demo yet
            continue
        if prev is not None and k < prev:
            out.append(cur)
            cur = {}
        if k != prev:
            cur[k] = h
        prev = k
    out.append(cur)
    # demoptr is an address in the heap (moves between builds): key = offset from the run's first frame
    return [{k - min(r): h for k, h in r.items()} for r in out if len(r) > 1]


def main():
    a, b = runs(sys.argv[1]), runs(sys.argv[2])
    total = bad = 0
    for i, (ra, rb) in enumerate(zip(a, b)):
        keys = sorted(set(ra) & set(rb))
        diff = [k for k in keys if ra[k] != rb[k]]
        total += len(keys)
        bad += len(diff)
        print(f"demo run {i}: {len(keys)} common frames, {len(diff)} differ" +
              (f", first key {diff[0]:#x}" if diff else ""))
    print(f"all: {total} frames compared, {bad} differ")
    sys.exit(1 if bad or not total else 0)


if __name__ == "__main__":
    main()
