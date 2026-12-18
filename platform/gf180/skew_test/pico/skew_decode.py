# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# skew_decode (MicroPython and CPython): skew_test UART frames -> per-tap error flags (README.md "Frame format").
# Tap geometry = tools/skew_map.py (sim/check.py checks that both agree).
COLS = (1, 3, 7)
N_ROWS = 12
DIRS = ("up", "dn")
MAGIC, TRAIL = 0xA5, 0x5A
CRC_POLY = 0x07
BYTE_MASK = 0xFF
MSB = 0x80
N_STK = len(COLS) * len(DIRS) * N_ROWS
NB = N_STK // 8
N_BYTES = NB + 4
IDX_CRC = NB + 2
PSEL_MASK = 1
SEQ_SHIFT = 1
UART_BITS = 10            # 8N1 bits per byte
BAUD_DIV = 16             # fabric clk per UART bit
WIN_CLKS = (1 << 11) * BAUD_DIV   # skew_ctrl WIN_T = 11


def taps():
    """canonical tap order: column, then up / dn, then row Y1..Y12"""
    return [(c, d, y) for c in COLS for d in DIRS for y in range(1, N_ROWS + 1)]


def sent_taps():
    """tap of each sticky bit in UART order (the sticky chain's last stage first, see syn/gen_probe.py)"""
    order = []
    for c in COLS:
        order += [(c, "up", y) for y in range(N_ROWS, 0, -1)]
        order += [(c, "dn", y) for y in range(1, N_ROWS + 1)]
    return order[::-1]


TAPS = taps()
_POS = {t: i for i, t in enumerate(TAPS)}
SENT_IDX = [_POS[t] for t in sent_taps()]


def crc8_bits(crc, byte):
    """bit-serial CRC-8 (poly 0x07, MSB-first register) over one byte's bits in wire order (LSB first)"""
    for k in range(8):
        fb = ((crc & MSB) >> 7) ^ ((byte >> k) & 1)
        crc = ((crc << 1) & BYTE_MASK) ^ (CRC_POLY if fb else 0)
    return crc


def decode(fr):
    """N_BYTES frame -> dict(seq, psel, fail[list of 0/1 in TAPS order]) or None (bad CRC)"""
    crc = 0
    for b in fr[1:IDX_CRC]:
        crc = crc8_bits(crc, b)
    if crc != fr[IDX_CRC]:
        return None
    fail = [0] * N_STK
    for j in range(N_STK):
        if (fr[2 + j // 8] >> (j % 8)) & 1:
            fail[SENT_IDX[j]] = 1
    return {"seq": fr[1] >> SEQ_SHIFT, "psel": fr[1] & PSEL_MASK, "fail": fail}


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


def fmt_counts(cnt):
    """per-tap failing-window counts (TAPS order) -> 'X1u ............ X1d ...' ('.' = 0, digits, '+' = >= 10)"""
    s = []
    i = 0
    for c in COLS:
        for d in DIRS:
            row = ""
            for _ in range(N_ROWS):
                n = cnt[i]
                row += "." if n == 0 else (str(n) if n < 10 else "+")
                i += 1
            s.append("X%d%s %s" % (c, d[0], row))
    return " ".join(s)
