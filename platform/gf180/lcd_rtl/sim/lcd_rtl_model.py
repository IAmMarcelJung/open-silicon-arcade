#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""lcd_rtl_model.py: what lcd_rtl_seq sends (byte streams per segment, picture per frame) and the CRC the fabric
reports. `lcd_rtl_model.py crc-table > ../pico/lcd_rtl_crc.py` writes the Pico's table; `picture N OUT.png` the
expected picture of frame N."""
import struct
import sys
import zlib
from pathlib import Path

W, H = 320, 240
CMD_SWRESET, CMD_SLPOUT, CMD_DISPON = 0x01, 0x11, 0x29
CMD_CASET, CMD_PASET, CMD_RAMWR = 0x2A, 0x2B, 0x2C
CMD_MADCTL, CMD_COLMOD = 0x36, 0x3A
MADCTL_LANDSCAPE_BGR, COLMOD_RGB565 = 0x28, 0x55
BYTE_BITS, BYTE_MASK = 8, 0xFF
CMD, DATA = 0, 1                  # D/C
KIND_START, KIND_FRAME = 0, 1     # report kinds

# picture (= lcd_test expected.png + frame number boxes)
R_SHIFT, G_SHIFT = 11, 5
RB_MAX, G_MAX = 31, 63
RAMP_STEPS = 32
LVL_BITS = 5                                      # palette entry = {R, G, B, level}
M_R, M_G, M_B, M_W = 4, 2, 1, 7
RAMPS = (M_R, M_G, M_B, M_W)                      # top to bottom
LVL_FULL = RAMP_STEPS - 1
N_BARS = 8                                        # bar b: R = ~b1, G = ~b2, B = ~b0
IDX_WHITE, IDX_GREEN, IDX_BLACK = M_W << LVL_BITS | LVL_FULL, M_G << LVL_BITS | LVL_FULL, 0
N_PAL = 256
BORDER = 2
HEADER_H, BARS_Y1, RAMP_Y0, RAMP_H = 40, 160, 160, 20
STEP_W = W // RAMP_STEPS
BAR_W = W // N_BARS
TEXT = "TOP LEFT"
TEXT_X, TEXT_Y, TEXT_SCALE = 8, 9, 3
GLYPH_W, GLYPH_H, GLYPH_ADV = 5, 7, 6
GLYPHS = {                                        # = lcd_test.py
    "T": (0x1F, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04),
    "O": (0x0E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E),
    "P": (0x1E, 0x11, 0x11, 0x1E, 0x10, 0x10, 0x10),
    "L": (0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x1F),
    "E": (0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x1F),
    "F": (0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x10),
    " ": (0,) * GLYPH_H,
}
BOX_BITS, BOX_X0, BOX_PITCH, BOX_W = 8, 160, 20, 10   # MSB left
BOX_Y0, BOX_Y1 = 12, 28
FRAME_MOD = 1 << BOX_BITS                             # the picture repeats every 256 frames

CRC_POLY, CRC_INIT, CRC_BITS = 0x1021, 0xFFFF, 16
CRC_MASK = (1 << CRC_BITS) - 1
CRC_TOP = 1 << (CRC_BITS - 1)


def palette(k):
    """RGB565 of palette entry k = {R, G, B, level}."""
    m, lvl = divmod(k, RAMP_STEPS)
    rb, g = lvl * RB_MAX // LVL_FULL, lvl * G_MAX // LVL_FULL
    return (rb << R_SHIFT if m & M_R else 0) | (g << G_SHIFT if m & M_G else 0) | (rb if m & M_B else 0)


def _text():
    px = set()
    for i, c in enumerate(TEXT):
        for gy, bits in enumerate(GLYPHS[c]):
            for gx in range(GLYPH_W):
                if bits >> (GLYPH_W - 1 - gx) & 1:
                    x0, y0 = TEXT_X + (i * GLYPH_ADV + gx) * TEXT_SCALE, TEXT_Y + gy * TEXT_SCALE
                    px.update((x0 + dx, y0 + dy) for dx in range(TEXT_SCALE) for dy in range(TEXT_SCALE))
    return px


TEXT_PX = _text()


def index(x, y, fr):
    """palette index of pixel (x, y) in frame fr."""
    if x < BORDER or x >= W - BORDER or y < BORDER or y >= H - BORDER:
        return IDX_WHITE
    if y < HEADER_H:
        if (x, y) in TEXT_PX:
            return IDX_WHITE
        b, off = divmod(x - BOX_X0, BOX_PITCH)
        if BOX_Y0 <= y < BOX_Y1 and 0 <= b < BOX_BITS and off < BOX_W and fr >> (BOX_BITS - 1 - b) & 1:
            return IDX_GREEN
        return IDX_BLACK
    if y < BARS_Y1:
        b = x // BAR_W
        return ((~b >> 1 & 1) * M_R | (~b >> 2 & 1) * M_G | (~b & 1) * M_B) << LVL_BITS | LVL_FULL
    return RAMPS[(y - RAMP_Y0) // RAMP_H] << LVL_BITS | x // STEP_W


def picture(fr):
    """RGB565 rows of frame fr."""
    return [[palette(index(x, y, fr)) for x in range(W)] for y in range(H)]


def _cmd(c, args=()):
    return [(CMD, c)] + [(DATA, a) for a in args]


def _window():
    last_col, last_row = W - 1, H - 1
    return (_cmd(CMD_CASET, (0, 0, last_col >> BYTE_BITS, last_col & BYTE_MASK)) +
            _cmd(CMD_PASET, (0, 0, last_row >> BYTE_BITS, last_row & BYTE_MASK)) + _cmd(CMD_RAMWR))


def start_stream():
    """(D/C, byte) of segment 0: start-up, window, clear to black (raw bytes)."""
    return (_cmd(CMD_SWRESET) + _cmd(CMD_SLPOUT) + _cmd(CMD_MADCTL, (MADCTL_LANDSCAPE_BGR,)) +
            _cmd(CMD_COLMOD, (COLMOD_RGB565,)) + _cmd(CMD_DISPON) + _window() + [(DATA, 0)] * (W * H * 2))


def _rows_stream(fr, y0, y1):
    s = []
    for y in range(y0, y1):
        for x in range(W):
            c = palette(index(x, y, fr))
            s += ((DATA, c >> BYTE_BITS), (DATA, c & BYTE_MASK))
    return s


def frame_stream(fr):
    """(D/C, byte) of the segment of picture frame fr."""
    return _window() + _rows_stream(fr, 0, H)


# CRC over {D/C, bit} pairs, MSB first: one SPI byte = 16 CRC input bits {dc, b7, dc, b6, .., dc, b0}
def _crc_bits(c, bits, n):
    for i in range(n - 1, -1, -1):
        c = ((c << 1) & CRC_MASK) ^ (CRC_POLY if ((c & CRC_TOP) != 0) ^ (bits >> i & 1) else 0)
    return c


_WORD = [[sum(((dc << 1 | (b >> i & 1)) << (2 * i)) for i in range(BYTE_BITS)) for b in range(N_PAL)]
         for dc in (CMD, DATA)]
_ZERO_HI = [_crc_bits(v << BYTE_BITS, 0, CRC_BITS) for v in range(N_PAL)]   # 16 zero bits after crc ^= word
_ZERO_LO = [_crc_bits(v, 0, CRC_BITS) for v in range(N_PAL)]


def crc(stream, c=CRC_INIT):
    for dc, b in stream:
        v = c ^ _WORD[dc][b]
        c = _ZERO_HI[v >> BYTE_BITS] ^ _ZERO_LO[v & BYTE_MASK]
    return c


def crc_table():
    """(start CRC, CRC of frames 0..255): only rows BOX_Y0..BOX_Y1 differ between frames; the rest is affine."""
    head = crc(_window() + _rows_stream(0, 0, BOX_Y0))
    tail = _rows_stream(0, BOX_Y1, H)
    c0 = crc(tail, 0)
    cols = [crc(tail, 1 << i) ^ c0 for i in range(CRC_BITS)]

    def finish(s):
        r = c0
        for i in range(CRC_BITS):
            if s >> i & 1:
                r ^= cols[i]
        return r
    return crc(start_stream()), [finish(crc(_rows_stream(f, BOX_Y0, BOX_Y1), head)) for f in range(FRAME_MOD)]


def write_png(path, fb):
    raw = bytearray()
    for row in fb:
        raw.append(0)
        for c in row:
            r, g, b = c >> R_SHIFT, c >> G_SHIFT & G_MAX, c & RB_MAX
            raw += bytes((r << 3 | r >> 2, g << 2 | g >> 4, b << 3 | b >> 2))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)) +
                           chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def read_png(path):
    """RGB rows of an 8-bit RGB PNG with filter 0 on every row (as write_png)."""
    d = Path(path).read_bytes()
    pos, idat, (w, h) = 8, b"", (0, 0)
    while pos < len(d):
        n, t = struct.unpack(">I4s", d[pos:pos + 8])
        body = d[pos + 8:pos + 8 + n]
        if t == b"IHDR":
            w, h = struct.unpack(">II", body[:8])
        elif t == b"IDAT":
            idat += body
        pos += 12 + n
    raw, stride = zlib.decompress(idat), 1 + 3 * w
    assert all(raw[y * stride] == 0 for y in range(h)), "PNG filter != 0"
    return [[tuple(raw[y * stride + 1 + 3 * x:y * stride + 4 + 3 * x]) for x in range(w)] for y in range(h)]


def rgb(fb):
    """RGB565 rows -> RGB rows (as write_png)."""
    out = []
    for row in fb:
        o = []
        for c in row:
            r, g, b = c >> R_SHIFT, c >> G_SHIFT & G_MAX, c & RB_MAX
            o.append((r << 3 | r >> 2, g << 2 | g >> 4, b << 3 | b >> 2))
        out.append(o)
    return out


def main(argv):
    if argv[:1] == ["crc-table"]:
        start, frames = crc_table()
        print("# generated by platform/gf180/lcd_rtl/sim/lcd_rtl_model.py crc-table: do not edit")
        print("# CRC-16/CCITT of the LCD bits ({D/C, SDO} per SCK rise) per lcd_rtl_seq segment")
        print("CRC_START = 0x%04X" % start)
        print("CRC_FRAME = (")
        for i in range(0, FRAME_MOD, BYTE_BITS):
            print("    " + " ".join("0x%04X," % c for c in frames[i:i + BYTE_BITS]))
        print(")")
    elif argv[:1] == ["picture"] and len(argv) == 3:
        write_png(argv[2], picture(int(argv[1])))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
