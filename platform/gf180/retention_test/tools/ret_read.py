#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""ret_read.py <log> [--json OUT]: read a pico/ret_run.py log. Per scenario and memory (RegFile nibbles X4Y1..12, SRAM
bytes X8Y2..12): words changed, their addresses, data bits changed per position (0->1 / 1->0: a D pin), address bits
constant over 2 or more changed words (a W_ADR / A pin), Hamming histogram, most common new values, and words that now
hold an earlier pattern at the same address (stale: a seed written before, or the powerup image).
Verdict per memory: flip (every change 1 bit, no common value), write (one new value in >= WRITE_SAME words, or a
stale pattern), multi (other multi-bit changes)."""
import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pico"))
import ret_map as rm  # noqa: E402

WRITE_SAME = 4           # words with the same new value: a write, not decay
TOP_VALUES = 3
RE_SCEN = re.compile(r"^scen (\S+) seed ([0-9a-f]{2}): (.*)$")
RE_WRITE = re.compile(r"^write (\S+) seed ([0-9a-f]{2}): (\S+)")
RE_IMG = re.compile(r"^img (\S+) ([0-9a-f]{2}) ([0-9a-f]+)$")


def words(data, u, n):
    """the words of memory (unit u, nibble n or None) as a list"""
    base = rm.unit_base(u)
    ws = data[base:base + rm.UNITS[u]]
    return list(ws) if n is None else [w >> (rm.NIB * n) & rm.NIB_MASK for w in ws]


def ranges(addrs):
    out, i = [], 0
    while i < len(addrs):
        j = i
        while j + 1 < len(addrs) and addrs[j + 1] == addrs[j] + 1:
            j += 1
        out.append(str(addrs[i]) if i == j else f"{addrs[i]}-{addrs[j]}")
        i = j + 1
    return ",".join(out)


def analyse(exp, got, stale, width):
    """one memory: exp / got word lists (width bits), stale = {source: word list}"""
    ch = [a for a, (e, g) in enumerate(zip(exp, got)) if e != g]
    if not ch:
        return None
    up, down = [0] * width, [0] * width
    ham = Counter()
    for a in ch:
        x = exp[a] ^ got[a]
        ham[bin(x).count("1")] += 1
        for b in range(width):
            if x >> b & 1:
                (up if got[a] >> b & 1 else down)[b] += 1
    abits = max(len(exp) - 1, 1).bit_length()
    a_and, a_or = (1 << abits) - 1, 0
    for a in ch:
        a_and &= a
        a_or |= a
    const = [f"A{b}={1 if a_and >> b & 1 else 0}" for b in range(abits)
             if len(ch) > 1 and ((a_and >> b & 1) or not (a_or >> b & 1))]
    vals = Counter(got[a] for a in ch).most_common(TOP_VALUES)
    st = {s: sum(1 for a in ch if w[a] == got[a]) for s, w in stale.items()}
    st = {s: n for s, n in st.items() if n}
    if vals[0][1] >= WRITE_SAME or (st and max(st.values()) * 2 >= len(ch)):
        verdict = "write"
    elif set(ham) == {1}:
        verdict = "flip"
    else:
        verdict = "multi"
    return {"changed": len(ch), "addrs": ranges(ch), "bit_up": up, "bit_down": down,
            "hamming": dict(sorted(ham.items())), "addr_const": const,
            "top_values": [[v, n] for v, n in vals], "stale": st, "verdict": verdict}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log")
    ap.add_argument("--json")
    args = ap.parse_args()
    imgs, scen, writes, order = {}, {}, {}, []
    for line in open(args.log, errors="replace"):
        line = line.strip()
        if m := RE_IMG.match(line):
            imgs[m[1]] = (int(m[2], 16), bytes.fromhex(m[3]))
        elif m := RE_SCEN.match(line):
            scen[m[1]] = (int(m[2], 16), m[3])
            order.append(m[1])
        elif m := RE_WRITE.match(line):
            writes[m[1]] = (int(m[2], 16), m[3])
    wnames = list(writes)              # log order
    out = {}
    print(f"ret_read: {len(order)} scenarios, writes: " + ", ".join(f"{n} {s:02x} {ok}" for n, (s, ok) in
                                                                    writes.items()))
    for name in order:
        seed, text = scen[name]
        res = {"seed": seed, "summary": text, "memories": {}}
        out[name] = res
        if name not in imgs:
            print(f"{name} (seed {seed:02x}): {text.split(';')[0]}")
            continue
        got_all = imgs[name][1]
        exp_all = rm.pattern(seed)
        print(f"{name} (seed {seed:02x}): {text.split(';')[0]}")
        for tname, u, n in rm.tiles():
            exp, got = words(exp_all, u, n), words(got_all, u, n)
            before = wnames[:wnames.index(name)] if name in wnames else wnames
            stale = {f"seed {writes[w][0]:02x} ({w})": words(rm.pattern(writes[w][0]), u, n) for w in before
                     if writes[w][0] != seed}
            if "powerup" in imgs:
                stale["powerup image"] = words(imgs["powerup"][1], u, n)
            r = analyse(exp, got, stale, rm.NIB if n is not None else 2 * rm.NIB)
            if r is None:
                continue
            res["memories"][tname] = r
            print(f"  {tname}: {r['verdict']}, {r['changed']}/{len(exp)} words at {r['addrs']}; bits 0->1 "
                  f"{r['bit_up']} 1->0 {r['bit_down']} (b0 first); hamming {r['hamming']}; "
                  f"addr const {' '.join(r['addr_const']) or '-'}; new values "
                  f"{', '.join(f'{v:x} x{c}' for v, c in r['top_values'])}"
                  + (f"; stale {r['stale']}" if r["stale"] else ""))
    if args.json:
        json.dump(out, open(args.json, "w"), indent=1)


if __name__ == "__main__":
    main()
