#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""bit_partial.py: gf180 partial configuration packets.

  bit_partial.py diff BASE.bit NEW.bit OUT.bin [--cols 2,3]   frames where NEW differs from BASE (optionally only these
                                                              columns), content from NEW
  bit_partial.py empty OUT.bin                                sync + desync, no frame
  bit_partial.py show FILE                                    frames in a packet / bitstream

Packet = the full bitstream's 5 header words (first byte 0x00: the board's config flash on the same wires sees a NOP;
the receiver ignores everything before the sync word) + one header word and NROWS row words per frame + desync.
Bitstream layout (fabric_config.sv): frame header = column << 27 | 1 << frame; rows top (Y13) first."""
import argparse
import struct
import sys

NCOLS = 9
NFRAMES = 20
NROWS = 14
HDR_WORDS = 5
SYNC = 0xFAB0FAB1
DESYNC = 0x00100000
DESYNC_BIT = 20
FRAME_WORDS = 1 + NROWS
COL_SHIFT = 27
FRAME_MASK = (1 << NFRAMES) - 1
BIT_WORDS = HDR_WORDS + NCOLS * NFRAMES * FRAME_WORDS + 1
# header words of a full bitstream (bit_gen.py): the board flash sees 0x00 first
PREFIX = (0x00AAFF01, 0x00000001, 0x00000000, 0x00000000, SYNC)


def words(path):
    d = open(path, "rb").read()
    return list(struct.unpack(">%dI" % (len(d) // 4), d))


def write(path, w):
    open(path, "wb").write(struct.pack(">%dI" % len(w), *w))


def frames_of_bit(w):
    """full bitstream -> {(col, frame): rows}; checks the layout."""
    if len(w) != BIT_WORDS or tuple(w[:HDR_WORDS]) != PREFIX or w[-1] != DESYNC:
        sys.exit("not a full gf180 bitstream (%d words)" % len(w))
    out = {}
    for c in range(NCOLS):
        for f in range(NFRAMES):
            i = HDR_WORDS + (c * NFRAMES + f) * FRAME_WORDS
            if w[i] != (c << COL_SHIFT | 1 << f):
                sys.exit("unexpected frame header %08x at word %d" % (w[i], i))
            out[(c, f)] = tuple(w[i + 1:i + FRAME_WORDS])
    return out


def packet(frames):
    """[(col, frame, rows)] -> packet words."""
    w: list[int] = list(PREFIX)
    for c, f, rows in frames:
        w.append(c << COL_SHIFT | 1 << f)
        w += rows
    w.append(DESYNC)
    return w


def emulate(stream, state=None):
    """fabric_config.sv FSM on a word stream -> ({(col, frame): rows} written, configured flag at the end).
    Frame header bits [19:0] are a frame MASK: every set bit is written with the same rows."""
    state = dict(state or {})
    st, configured, hdr, rows = "idle", None, 0, []
    for x in stream:
        if st == "idle":
            if x == SYNC:
                st, configured = "header", False
        elif st == "header":
            if x >> DESYNC_BIT & 1:
                st, configured = "idle", True
            else:
                st, hdr, rows = "data", x, []
        else:
            rows.append(x)
            if len(rows) == NROWS:
                c = hdr >> COL_SHIFT
                for f in range(NFRAMES):
                    if hdr >> f & 1:
                        state[(c, f)] = tuple(rows)
                st = "header"
    return state, configured


def show(path):
    w = words(path)
    st, conf = emulate(w)
    print("%s: %d words, %d frames, configured at end: %s" % (path, len(w), len(st), conf))
    cols = sorted({c for c, _ in st})
    for c in cols:
        print("  col %d frames %s" % (c, ",".join(str(f) for cc, f in sorted(st) if cc == c)))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("diff")
    d.add_argument("base")
    d.add_argument("new")
    d.add_argument("out")
    d.add_argument("--cols", default="", help="comma list: only frames in these columns")
    e = sub.add_parser("empty")
    e.add_argument("out")
    s = sub.add_parser("show")
    s.add_argument("file")
    a = ap.parse_args()
    if a.cmd == "show":
        show(a.file)
        return
    if a.cmd == "empty":
        write(a.out, packet([]))
        return
    base, new = frames_of_bit(words(a.base)), frames_of_bit(words(a.new))
    cols = {int(c) for c in a.cols.split(",") if c}
    sel = [(c, f, new[(c, f)]) for (c, f) in sorted(new) if new[(c, f)] != base[(c, f)] and (not cols or c in cols)]
    if not sel:
        sys.exit("no differing frames")
    write(a.out, packet(sel))
    print("%s: %d frames (%s)" % (a.out, len(sel), " ".join("X%d.f%d" % (c, f) for c, f, _ in sel)))


if __name__ == "__main__":
    main()
