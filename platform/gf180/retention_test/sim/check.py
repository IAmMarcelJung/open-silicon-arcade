#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""check.py <tb.txt>: check the testbench log of tb_retention.sv: every frame CRC-clean (pico/ret_decode.py), data =
the memory image of its step (M line) or the write pattern (pico/ret_map.py), header fields, dropped commands,
contents unchanged while rst_n was low."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pico"))
import ret_map as rm  # noqa: E402
import ret_decode as rd  # noqa: E402

SEED1, SEED2 = 0x3C, 0xC3
# label: (seq, wcnt, after_wr, seed, expected data: image label or ("pat", seed))
WANT = {
    "powerup": (1, 0, False, 0, "powerup"),
    "badkey": (2, 0, False, 0, "badkey"),
    "write1": (3, 1, True, SEED1, ("pat", SEED1)),
    "after_rst": (1, 0, False, 0, "after_rst"),
    "write2": (2, 1, True, SEED2, ("pat", SEED2)),
    "read2": (3, 1, False, SEED2, "read2"),
}
FRAMES_AT = {"badkey": 1, "write1": 3}       # frames received by then (dropped commands send none)


def main():
    img, frames, counts, errs = {}, [], {}, []
    for line in open(sys.argv[1]):
        k, label, v = line.split()
        if k == "M":
            img[label] = bytes.fromhex(v)
        elif k == "F":
            frames.append((label, bytes.fromhex(v)))
        elif k == "N":
            counts[label] = int(v)
    if img["start"] != img["powerup"]:
        errs.append("contents changed while rst_n was low")
    if img["after_rst"] != rm.pattern(SEED1):
        errs.append("rst_n pulse changed the contents")
    for label, n in FRAMES_AT.items():
        if counts.get(label) != n:
            errs.append(f"{label}: {counts.get(label)} frames, want {n} (a dropped command answered)")
    seen = []
    for label, raw in frames:
        out = rd.Parser().feed(raw)
        if [k for k, _ in out] != ["frame"]:
            errs.append(f"{label}: decode {[k for k, _ in out]}")
            continue
        f = out[0][1]
        seq, wcnt, aw, seed, src = WANT[label]
        exp = rm.pattern(src[1]) if isinstance(src, tuple) else img[src]
        got = (f["seq"], f["wcnt"], f["after_wr"], f["seed"])
        if got != (seq, wcnt, aw, seed):
            errs.append(f"{label}: header {got}, want {(seq, wcnt, aw, seed)}")
        if f["data"] != exp:
            bad = sum(1 for x, y in zip(f["data"], exp) if x != y)
            errs.append(f"{label}: {bad} data bytes differ")
        seen.append(label)
    if seen != list(WANT):
        errs.append(f"frames {seen}, want {list(WANT)}")
    if errs:
        print("CHECK FAIL:\n  " + "\n  ".join(errs))
        sys.exit(1)
    print(f"CHECK PASS: {len(seen)} frames (CRC, header, data), dropped commands, write gate")


main()
