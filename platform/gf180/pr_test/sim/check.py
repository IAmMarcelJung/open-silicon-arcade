#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""check.py <uart.hex> <A|B> <busy_clks> <nloads>: the RTL stream decodes with pico/pr_decode.py: tables, keeper
relation, consecutive seq, busy counter = busy_clks per finished load."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pico"))
import pr_decode as pd  # noqa: E402

MIN_FRAMES = 30
hexfile, var, busy_clks, nloads = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
data = bytes(int(x, 16) for x in Path(hexfile).read_text().split())
p = pd.Parser()
frames = [e[1] for e in p.feed(data) if e[0] == "frame"]
err = []
if len(frames) < MIN_FRAMES:
    err.append("only %d frames" % len(frames))
for i, f in enumerate(frames):
    if pd.variant(f) != var:
        err.append("frame %d: tab %02x, variant %s" % (i, f["tab"], pd.variant(f)))
    if not pd.keeper_ok(f):
        err.append("frame %d: keeper cyc %x seq %x" % (i, f["cyc"], f["seq"]))
    if i and f["seq"] != frames[i - 1]["seq"] + 1:
        err.append("frame %d: seq jump" % i)
    # snapshot inside a busy pulse: partial count of the current load
    if not (f["nload"] - 1) * busy_clks < f["bcnt"] <= f["nload"] * busy_clks:
        err.append("frame %d: bcnt %d for %d loads" % (i, f["bcnt"], f["nload"]))
last = frames[-1] if frames else {"nload": -1}
if last["nload"] != nloads:
    err.append("nload %d, want %d" % (last["nload"], nloads))
print("%d frames, last %s" % (len(frames), last))
print("\n".join(err[:20]) or "PASS")
sys.exit(1 if err else 0)
