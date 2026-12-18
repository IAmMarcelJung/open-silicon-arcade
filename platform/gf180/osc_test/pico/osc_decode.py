# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# osc_decode: osc_test UART frames (MicroPython and CPython). Frame (12 B, multi-byte fields LSB first):
#   A5 | seq[15:0] | mul: rise[15:0] high[15:0] | rf: rise[15:0] high[15:0] | 5A
MAGIC, TRAIL = 0xA5, 0x5A
PROBES = ("mul", "rf")          # = osc_test_top probe order
FIELD_BYTES = 2
N_FRAME = 3 + 2 * FIELD_BYTES * len(PROBES) + 1
WIN_LOG2 = 15                   # osc_test WIN_LOG2: one frame per 32768 clk
WIN = 1 << WIN_LOG2
SEQ_MASK = (1 << 16) - 1


def le(b):
    v = 0
    for i, x in enumerate(b):
        v |= x << (8 * i)
    return v


def parse(f):
    out = {"seq": le(f[1:3])}
    for i, p in enumerate(PROBES):
        o = 3 + 2 * FIELD_BYTES * i
        out[p] = (le(f[o:o + FIELD_BYTES]), le(f[o + FIELD_BYTES:o + 2 * FIELD_BYTES]))
    return out


def encode(seq, counts):
    """frame bytes as the RTL sends them; counts = [(rise, high)] per probe (host mock)."""
    out = [MAGIC, seq & 0xFF, seq >> 8 & 0xFF]
    for rise, high in counts:
        out += [rise & 0xFF, rise >> 8 & 0xFF, high & 0xFF, high >> 8 & 0xFF]
    return bytes(out + [TRAIL])


def frame_ok(fr):
    """counter values possible for one window."""
    return all(r <= WIN // 2 and h <= WIN and r <= h for r, h in (fr[p] for p in PROBES))


def seq_breaks(frames):
    """windows where seq did not step by one (design upset or lost bytes)."""
    return sum(1 for a, b in zip(frames, frames[1:]) if b["seq"] != (a["seq"] + 1) & SEQ_MASK)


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
