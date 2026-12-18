#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""check.py <uart.hex> --bad <tiles> --port A|B|AB|any: every window must fail exactly <tiles> (empty = pass)
on the given port(s); every dump must be bad exactly on --dumpbad (default <tiles>). Prints the decoded stream."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pico"))
import rf_decode as rd  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("hexfile")
ap.add_argument("--bad", default="", help="comma list of tile indices")
ap.add_argument("--port", default="any")
ap.add_argument("--wins", type=int, default=3)
ap.add_argument("--dumps", type=int, default=0)
ap.add_argument("--dumpbad", default=None, help="tiles bad in the dump (default = --bad)")
a = ap.parse_args()
bad = {int(x) for x in a.bad.split(",") if x}
dbad = bad if a.dumpbad is None else {int(x) for x in a.dumpbad.split(",") if x}
data = bytes(int(x, 16) for x in Path(a.hexfile).read_text().split())
ev = rd.Parser().feed(data)
ok = True
nsum = ndump = 0
for e in ev:
    if e[0] == "sum":
        s = e[1]
        nsum += 1
        print(rd.fmt_sum(s))
        fa, fb = set(rd.tiles(s["fa"])), set(rd.tiles(s["fb"]))
        want = {"A": (bad, set()), "B": (set(), bad), "AB": (bad, bad)}.get(a.port)
        good = (fa, fb) == want if want else (fa | fb) == bad
        ok &= good
    elif e[0] == "dump":
        ndump += 1
        print(rd.fmt_dump(e[1]))
        ok &= set(e[1]) == dbad
    else:
        print("JUNK byte")
        ok = False
ok &= nsum == a.wins and ndump == a.dumps
print("CHECK", "PASS" if ok else "FAIL", "(%d summaries, %d dumps)" % (nsum, ndump))
sys.exit(0 if ok else 1)
