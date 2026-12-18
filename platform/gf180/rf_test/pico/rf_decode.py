# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# rf_decode: parse the rf_test UART stream (MicroPython and CPython).
# Summary frame (10 B): A5 | ver<<4|areg<<3|breg<<2|dump<<1 | 00 | win (8 bit, wraps) | fa[7:0] | fb[3:0]<<4|fa[11:8] |
#   fb[11:4] | ff_v<<7|ff_port<<6|ff_r2<<5|ff_p | ff_a | 5A.  Dump (386 B, after a summary with dump=1):
#   D5 | 12 tiles x 32 addr x (AD<<4 | BD), A_ADR = B_ADR | 5D.
MAGIC, TRAIL, D_MAGIC, D_TRAIL = 0xA5, 0x5A, 0xD5, 0x5D
N_SUM = 10
NT = 12
NA = 32
N_DUMP = NT * NA
NIB = 0xF
PAT_NAMES = ("zero", "ones", "chk", "chkn", "adr", "adrx", "adrn", "adrxn")
P_DUMP = 7                      # last pattern of a pass (adrxn) = dump content
ADR_HI = 0x10                   # address bit 4
TILE_Y0 = 1                     # tile t = X4Y(t + 1)


def pat(p, a):
    if p == 0:
        return 0
    if p == 1:
        return NIB
    if p == 2:
        return 0b0101 ^ (NIB if a & 1 else 0)
    if p == 3:
        return 0b1010 ^ (NIB if a & 1 else 0)
    if p == 4:
        return a & NIB
    if p == 5:
        return (a & NIB) ^ (NIB if a & ADR_HI else 0)
    if p == 6:
        return ~a & NIB
    return (~a & NIB) ^ (NIB if a & ADR_HI else 0)


def tiles(mask):
    return [t for t in range(NT) if mask >> t & 1]


def tile_name(t):
    return "X4Y%d" % (t + TILE_Y0)


def parse_summary(f):
    fa = f[4] | (f[5] & NIB) << 8
    fb = f[5] >> 4 | f[6] << 4
    return {
        "ver": f[1] >> 4, "areg": f[1] >> 3 & 1, "breg": f[1] >> 2 & 1, "dump": f[1] >> 1 & 1,
        "win": f[3], "fa": fa, "fb": fb,
        "ff": (f[7] >> 7) and {"port": "B" if f[7] >> 6 & 1 else "A", "pass": 2 if f[7] >> 5 & 1 else 1,
                               "pat": PAT_NAMES[f[7] & 7],
                               "addr": f[8] & 0x1F} or None,
    }


def check_dump(d):
    """d = 384 data bytes -> {tile: [(addr, got_A, got_B, expected)]} for mismatching words."""
    bad = {}
    for t in range(NT):
        for a in range(NA):
            v = d[t * NA + a]
            e = pat(P_DUMP, a) ^ t
            if v >> 4 != e or v & NIB != e:
                bad.setdefault(t, []).append((a, v >> 4, v & NIB, e))
    return bad


class Parser:
    """feed(bytes) -> list of events: ("sum", dict) | ("dump", bad_dict, raw) | ("junk", n)."""

    def __init__(self):
        self.buf = bytearray()
        self.want_dump = False

    def feed(self, data):
        self.buf.extend(data)
        ev = []
        while True:
            b = self.buf
            if self.want_dump:
                if len(b) < N_DUMP + 2:
                    break
                if b[0] == D_MAGIC and b[N_DUMP + 1] == D_TRAIL:
                    raw = bytes(b[1:N_DUMP + 1])
                    ev.append(("dump", check_dump(raw), raw))
                    self.buf = b[N_DUMP + 2:]
                else:
                    ev.append(("junk", 1))
                    self.buf = b[1:]
                self.want_dump = False
                continue
            if len(b) < N_SUM:
                break
            if b[0] == MAGIC and b[N_SUM - 1] == TRAIL:
                s = parse_summary(b[:N_SUM])
                self.buf = b[N_SUM:]
                self.want_dump = bool(s["dump"])
                ev.append(("sum", s))
            else:
                ev.append(("junk", 1))
                self.buf = b[1:]
        return ev


def fmt_sum(s):
    r = "win %5d  A fail %-24s B fail %-24s" % (
        s["win"], ",".join(tile_name(t) for t in tiles(s["fa"])) or "-",
        ",".join(tile_name(t) for t in tiles(s["fb"])) or "-")
    if s["ff"]:
        r += "  first: port %s R%d %s addr %d" % (s["ff"]["port"], s["ff"]["pass"], s["ff"]["pat"], s["ff"]["addr"])
    return r


def fmt_dump(bad):
    if not bad:
        return "dump: all 12 tiles x 32 words OK (ports A and B)"
    lines = []
    for t in sorted(bad):
        w = bad[t]
        lines.append("dump %s: %d/%d words bad, e.g. " % (tile_name(t), len(w), NA) +
                     " ".join("a%d:A%x/B%x/exp%x" % x for x in w[:4]))
    return "\n".join(lines)
