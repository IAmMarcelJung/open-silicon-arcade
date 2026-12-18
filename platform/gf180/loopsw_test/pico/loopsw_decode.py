# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# loopsw_decode: loopsw_test UART frames (MicroPython and CPython; layout in loopsw_map.py):
#   A5 | seq | {pen, psel, writes[5:0]} | near[7:0] near[11:8] | far[7:0] far[11:8] | 32 x {0, word} | xor | 5A
import loopsw_map as lm

SEQ_STALE = 0           # window 0 starts at the reset release: its stickies are stale
BYTE_MASK = 0xFF
WCNT_MOD = lm.WCNT_MASK + 1


def chk(b):
    x = 0
    for v in b[lm.IDX_SEQ:lm.IDX_CHK]:
        x ^= v
    return x


def parse(f):
    st = f[lm.IDX_STATUS]
    stk = []
    for r in range(len(lm.RULERS)):
        o = lm.IDX_STK + lm.STK_BYTES * r
        stk.append(f[o] | f[o + 1] << 8)
    return {"seq": f[lm.IDX_SEQ], "pen": bool(st & lm.STATUS_PEN), "psel": bool(st & lm.STATUS_PSEL),
            "wcnt": st & lm.WCNT_MASK, "stk": stk, "ram": list(f[lm.IDX_RAM:lm.IDX_CHK])}


def encode(seq, pen, psel, wcnt, stk, ram):
    """frame bytes as the RTL sends them (host mock)"""
    out = [lm.MAGIC, seq & BYTE_MASK, (lm.STATUS_PEN if pen else 0) | (lm.STATUS_PSEL if psel else 0) |
           (wcnt & lm.WCNT_MASK)]
    for s in stk:
        out += [s & BYTE_MASK, s >> 8 & BYTE_MASK]
    out += list(ram)
    out.append(chk(out))
    return bytes(out + [lm.TRAIL])


def fails(fr, r):
    """tap k of ruler r failed in this window -> list of 0/1"""
    return [fr["stk"][r] >> k & 1 for k in range(lm.NTAP)]


class Parser:
    """feed(bytes) -> list of ("frame", dict) / ("crc", 1) / ("junk", n)"""

    def __init__(self):
        self.buf = b""

    def feed(self, data):
        self.buf += data
        out = []
        junk = 0
        n = lm.N_BYTES
        while len(self.buf) >= n:
            if self.buf[0] == lm.MAGIC and self.buf[n - 1] == lm.TRAIL:
                f = self.buf[:n]
                self.buf = self.buf[n:]
                if chk(f) == f[lm.IDX_CHK] and all(w <= lm.WORD_MASK for w in f[lm.IDX_RAM:lm.IDX_CHK]):
                    out.append(("frame", parse(f)))
                else:
                    out.append(("crc", 1))
            else:
                self.buf = self.buf[1:]
                junk += 1
        if junk:
            out.append(("junk", junk))
        return out
