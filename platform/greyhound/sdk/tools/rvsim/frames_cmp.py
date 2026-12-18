#!/usr/bin/env python3
"""frames_cmp.py — compare two rvsim -K/-H frame hash files ("key hash" per line).

Only keys (e.g. gametic) seen exactly once in both files are compared: repeated keys are
frames without a tic advance (wipe, menus), whose count depends on speed.

  frames_cmp.py ref/frames.txt new/frames.txt [--min-keys N]
Exit 1 on any hash mismatch or fewer than N common keys.
"""
import argparse
import collections
import sys

DEFAULT_MIN_KEYS = 100
MAX_LIST = 20


def load(path):
    h = collections.defaultdict(list)
    with open(path) as f:
        for line in f:
            k, v = line.split()
            h[int(k)].append(v)
    return h


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ref")
    ap.add_argument("new")
    ap.add_argument("--min-keys", type=int, default=DEFAULT_MIN_KEYS)
    a = ap.parse_args()
    ref, new = load(a.ref), load(a.new)
    once = lambda h: {k for k, v in h.items() if len(v) == 1}
    common = sorted(once(ref) & once(new))
    bad = [k for k in common if ref[k][0] != new[k][0]]
    print(f"frames_cmp: {a.ref} vs {a.new}")
    print(f"  hits: {sum(map(len, ref.values()))} / {sum(map(len, new.values()))}; "
          f"unique keys: {len(once(ref))} / {len(once(new))}; repeated keys: "
          f"{len(ref) - len(once(ref))} / {len(new) - len(once(new))}")
    if common:
        print(f"  compared {len(common)} keys ({common[0]}..{common[-1]}): {len(common) - len(bad)} identical, "
              f"{len(bad)} differ")
    for k in bad[:MAX_LIST]:
        print(f"    key {k}: {ref[k][0]} vs {new[k][0]}")
    ok = not bad and len(common) >= a.min_keys
    print("  FRAMES IDENTICAL" if ok else f"  FAIL (need 0 differ and >= {a.min_keys} keys)")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
