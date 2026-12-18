# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# skew2_decode (MicroPython and CPython): skew2_test UART frames -> mode, per-tap error flags, ring edge count
# (README.md "Frame format"). Tap geometry and mode table = tools/skew2_map.py (sim/check.py checks that both agree).
COLS = (1, 3, 7)
DIRS = ("up", "dn")
N_ROWS = 12
TAP_ROWS = {"up": tuple(range(12, 1, -1)), "dn": tuple(range(1, 12))}
MAGIC, TRAIL = 0xA5, 0x5A
CRC_POLY = 0x07
BYTE_MASK = 0xFF
MSB = 0x80
N_STK_SENT = 72
NB = N_STK_SENT // 8
N_BYTES = NB + 6
IDX_META, IDX_STK0 = 1, 2
IDX_CNT = NB + 2
IDX_CRC = NB + 4
MODE_MASK = 0x0F
SEQ_SHIFT = 4
UART_BITS = 10            # 8N1 bits per byte
BAUD_DIV = 16             # fabric clk per UART bit
WIN_T = 10                # skew2_test_top WIN_T: window = 2^WIN_T ticks
WIN_CLKS = (1 << WIN_T) * BAUD_DIV
ACC_TICKS = (1 << WIN_T) - 1                    # acc: after one guard tick, for 2^WIN_T - 1 ticks (skew2_ctrl)
ACC_CLKS = ACC_TICKS * BAUD_DIV                 # clk per window in which the taps and the edge counter count
# window modes (tools/skew2_map.py MODES): tag, active chain indices (into CHAINS), ring; per variant (skew2_map
# VARIANTS: v2 = skew2.bit, v2b = skew2b.bit with the twins aL0n / aL3n after aL0 / aL3); set_variant() picks one
CHAINS = [(c, d) for c in COLS for d in DIRS]
ALL = tuple(range(len(CHAINS)))
VARIANTS = ("v2", "v2b")
TWIN_L = (0, 3)
MODES_V2 = ([("aL%d" % L, ALL, None) for L in range(4)]
            + [("s%d%s" % (c, d[0]), (i,), None) for i, (c, d) in enumerate(CHAINS)]
            + [("qRV", (), "V"), ("qRL", (), "L"), ("aRV", ALL, "V"), ("aRL", ALL, "L")])


def modes_of(variant):
    if variant not in VARIANTS:
        raise ValueError("variant %r: one of %r" % (variant, VARIANTS))
    out = list(MODES_V2)
    if variant == "v2b":
        for L in reversed(TWIN_L):
            i = out.index(("aL%d" % L, ALL, None))
            out.insert(i + 1, ("aL%dn" % L, ALL, None))
    return out


def set_variant(variant):
    global VARIANT, MODES, N_MODES
    VARIANT, MODES = variant, modes_of(variant)
    N_MODES = len(MODES)


def variant_of(bitstream):
    """bitstream file name -> variant (skew2b*.bit = v2b)"""
    return "v2b" if bitstream.split("/")[-1].startswith("skew2b") else "v2"


set_variant(VARIANTS[0])


def taps():
    """canonical tap order: column, up / dn, rows in chain order (launch row first)"""
    return [(c, d, y) for c, d in CHAINS for y in TAP_ROWS[d]]


TAPS = taps()
N_TAPS = len(TAPS)
# sticky chain: first stage = TAPS[0] .. last stage = TAPS[-1]; the UART sends the last stage first
SENT_IDX = list(range(N_TAPS - 1, -1, -1))
GROUP = {}                # chain index -> first tap index (taps of a chain are consecutive)
for _i, (_c, _d, _y) in enumerate(TAPS):
    GROUP.setdefault(CHAINS.index((_c, _d)), _i)


def crc8_bits(crc, byte):
    """bit-serial CRC-8 (poly 0x07, MSB-first register) over one byte's bits in wire order (LSB first)"""
    for k in range(8):
        fb = ((crc & MSB) >> 7) ^ ((byte >> k) & 1)
        crc = ((crc << 1) & BYTE_MASK) ^ (CRC_POLY if fb else 0)
    return crc


def decode(fr):
    """N_BYTES frame -> dict(seq, mode, fail[0/1 in TAPS order], cnt) or None (bad CRC)"""
    crc = 0
    for b in fr[1:IDX_CRC]:
        crc = crc8_bits(crc, b)
    if crc != fr[IDX_CRC]:
        return None
    fail = [0] * N_TAPS
    for j in range(N_TAPS):
        if (fr[IDX_STK0 + j // 8] >> (j % 8)) & 1:
            fail[SENT_IDX[j]] = 1
    return {"seq": fr[IDX_META] >> SEQ_SHIFT, "mode": fr[IDX_META] & MODE_MASK, "fail": fail,
            "cnt": fr[IDX_CNT] | (fr[IDX_CNT + 1] << 8)}


class Parser:
    """byte stream -> events ('frame', dict) / ('crc', 1) / ('junk', nbytes)"""
    def __init__(self):
        self.buf = bytearray()

    def feed(self, data):
        self.buf += data
        out = []
        while True:
            i = self.buf.find(bytes((MAGIC,)))
            if i < 0:
                if self.buf:
                    out.append(("junk", len(self.buf)))
                self.buf = bytearray()
                return out
            if i:
                out.append(("junk", i))
                self.buf = self.buf[i:]
            if len(self.buf) < N_BYTES:
                return out
            fr = bytes(self.buf[:N_BYTES])
            if fr[-1] != TRAIL:
                out.append(("junk", 1))
                self.buf = self.buf[1:]
                continue
            d = decode(fr)
            out.append(("frame", d) if d else ("crc", 1))
            self.buf = self.buf[N_BYTES:]


def fmt_chain(cnt, ch):
    """one chain's failing-window counts as 'X1u ' + rows Y1..Y12 ('.' = 0, digit, '+' = >= 10, '_' = no tap)"""
    c, d = CHAINS[ch]
    i0 = GROUP[ch]
    by_row = {TAPS[i0 + k][2]: cnt[i0 + k] for k in range(len(TAP_ROWS[d]))}
    row = ""
    for y in range(1, N_ROWS + 1):
        n = by_row.get(y)
        row += "_" if n is None else ("." if n == 0 else (str(n) if n < 10 else "+"))
    return "X%d%s %s" % (c, d[0], row)
