# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# pr_decode: pr_test UART frames (MicroPython and CPython). Frame (14 B, multi-byte fields LSB first):
#   A5 | seq[23:0] | cyc[31:0] | tab | bcnt[23:0] | nload | 5A
MAGIC, TRAIL = 0xA5, 0x5A
N_FRAME = 14
FRAME_LOG2 = 14                 # pr_test FRAME_LOG2: one frame per 16384 clk (MicroPython keeps up)
SEQ_MASK = (1 << 24) - 1
CYC_MASK = (1 << 32) - 1
NLOAD_MASK = 0xFF
BCNT_MASK = (1 << 24) - 1
WORD_BYTES = 4
NLUT = 8
LUT_W = 16
NSEL = 16                       # LUT input = seq[3:0]
# = rtl/pr_test.sv INIT_A / INIT_B (sim/check.py proves it on the RTL stream)
INIT_A = 0x0FF033CC5A5AC3C39966F00FA55A6996
INIT_B = 0xF00FCC33A5A53C3C66990FF05AA59669


def table(init):
    """LUT INITs -> tab byte per sel."""
    t = []
    for s in range(NSEL):
        b = 0
        for i in range(NLUT):
            b |= (init >> (LUT_W * i + s) & 1) << i
        t.append(b)
    return t


TAB = {"A": table(INIT_A), "B": table(INIT_B)}
ALL_LUTS = (1 << NLUT) - 1
# LUT bits per fabric column in the pinned pr_a / pr_b placement (sim/lut_map.py checks it on design_out.json)
COL_LUTS = {1: 0x06, 2: 0x30, 3: 0x01, 5: 0xC8}


def le(b):
    v = 0
    for i, x in enumerate(b):
        v |= x << (8 * i)
    return v


def parse(f):
    return {"seq": le(f[1:4]), "cyc": le(f[4:8]), "tab": f[8], "bcnt": le(f[9:12]), "nload": f[12]}


def encode(seq, tab, bcnt, nload):
    """frame bytes as the RTL sends them (host mock)."""
    cyc = (seq << FRAME_LOG2) & CYC_MASK
    out = [MAGIC]
    for v, n in ((seq, 3), (cyc, 4)):
        out += [v >> (8 * i) & 0xFF for i in range(n)]
    out.append(tab)
    out += [bcnt >> (8 * i) & 0xFF for i in range(3)]
    out += [nload & NLOAD_MASK, TRAIL]
    return bytes(out)


def variant(fr):
    """'A', 'B' or None (tab matches neither table for this sel)."""
    s = fr["seq"] % NSEL
    for k in TAB:
        if TAB[k][s] == fr["tab"]:
            return k
    return None


def b_mask(fr):
    """LUT bits that show variant B (B = ~A per bit, so every bit is A or B)."""
    return ~(fr["tab"] ^ TAB["B"][fr["seq"] % NSEL]) & ALL_LUTS


def keeper_ok(fr):
    """cyc = seq << FRAME_LOG2 while neither counter restarted or flipped a bit."""
    return fr["cyc"] == (fr["seq"] << FRAME_LOG2) & CYC_MASK


class Parser:
    """feed(bytes) -> list of ("frame", dict) / ("junk", n)."""

    def __init__(self):
        self.buf = b""

    def feed(self, data):
        self.buf += data
        out = []
        junk = 0
        while len(self.buf) >= N_FRAME:
            if self.buf[0] == MAGIC and self.buf[N_FRAME - 1] == TRAIL:
                out.append(("frame", parse(self.buf[:N_FRAME])))
                self.buf = self.buf[N_FRAME:]
            else:
                self.buf = self.buf[1:]
                junk += 1
        if junk:
            out.append(("junk", junk))
        return out
