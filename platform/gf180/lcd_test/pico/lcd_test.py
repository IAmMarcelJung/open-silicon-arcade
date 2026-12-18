# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# lcd_test (MicroPython on the board RP2040): load the LCD pass-through bitstream, start the ILI9341 on J13 (Bank3) with
# Doom's settings (platform/gf180/doom/lcd.c) and draw the test picture (README.md).
#   import lcd_test; lcd_test.run()                       # SPI 4 MHz
#   lcd_test.run(baud=lcd_test.BAUD_SLOW)                 # fallback
from machine import Pin, SPI
import time
import gf180_board as board

BITSTREAM = "lcd_test.bit"
PIN_RST_N, PIN_SCK, PIN_MOSI, PIN_DC, PIN_CS_N = 8, 10, 11, 12, 13
SPI_ID = 1
BAUD = 4_000_000
BAUD_SLOW = 500_000
BAUD_MAX = 10_000_000             # ILI9341 serial write cycle >= 100 ns

CMD_SWRESET, CMD_SLPOUT, CMD_DISPON = 0x01, 0x11, 0x29
CMD_CASET, CMD_PASET, CMD_RAMWR = 0x2A, 0x2B, 0x2C
CMD_MADCTL, CMD_COLMOD = 0x36, 0x3A
MADCTL_LANDSCAPE_BGR = 0x28       # MV | BGR, as Doom
COLMOD_RGB565 = 0x55
RST_LOW_MS = 10                   # >= 10 us
RST_WAIT_MS = 120                 # reset -> sleep out allowed
SWRESET_MS = 120                  # 5 ms before the next command, 120 ms before SLPOUT
SLPOUT_MS = 120

W, H = 320, 240
PX = 2                            # bytes per pixel (RGB565, big endian)
BYTE_BITS, BYTE_MASK = 8, 0xFF
WHITE, YELLOW, CYAN, GREEN = 0xFFFF, 0xFFE0, 0x07FF, 0x07E0
MAGENTA, RED, BLUE, BLACK = 0xF81F, 0xF800, 0x001F, 0x0000
BARS = (WHITE, YELLOW, CYAN, GREEN, MAGENTA, RED, BLUE, BLACK)
RAMP_STEPS = 32                   # 5-bit levels
R_SHIFT, G_SHIFT = 11, 5
G_MAX, RB_MAX = 63, 31

# rows: header (text) | colour bars | red, green, blue, grey ramps; white border on top of everything
HEADER_H = 40
BARS_Y0, BARS_Y1 = HEADER_H, 160
RAMP_Y0, RAMP_H = BARS_Y1, 20
BORDER = 2
TEXT = "TOP LEFT"
TEXT_X, TEXT_Y, TEXT_SCALE = 8, 9, 3
GLYPH_W, GLYPH_H, GLYPH_ADV = 5, 7, 6
GLYPHS = {                        # 5x7, MSB = left column
    "T": (0x1F, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04),
    "O": (0x0E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E),
    "P": (0x1E, 0x11, 0x11, 0x1E, 0x10, 0x10, 0x10),
    "L": (0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x1F),
    "E": (0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x1F),
    "F": (0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x10),
    " ": (0,) * GLYPH_H,
}


def ramp(level, ch):
    """RGB565 of ramp step `level` (0..RAMP_STEPS-1) for channel 'r', 'g', 'b' or 'w' (grey)."""
    rb = level * RB_MAX // (RAMP_STEPS - 1)
    g = level * G_MAX // (RAMP_STEPS - 1)
    return {"r": rb << R_SHIFT, "g": g << G_SHIFT, "b": rb, "w": rb << R_SHIFT | g << G_SHIFT | rb}[ch]


def _row(colour_at):
    b = bytearray(W * PX)
    for x in range(W):
        c = WHITE if x < BORDER or x >= W - BORDER else colour_at(x)
        b[PX * x] = c >> BYTE_BITS
        b[PX * x + 1] = c & BYTE_MASK
    return b


def _text_cols(gy):
    """x of the text pixels in glyph row gy."""
    xs = []
    for i, ch in enumerate(TEXT):
        bits = GLYPHS[ch][gy]
        for gx in range(GLYPH_W):
            if bits >> (GLYPH_W - 1 - gx) & 1:
                x0 = TEXT_X + (i * GLYPH_ADV + gx) * TEXT_SCALE
                xs.extend(range(x0, x0 + TEXT_SCALE))
    return xs


def rows():
    """yield the picture row by row (one row buffer: the Pico has no room for a frame)."""
    bar_w = W // len(BARS)
    step_w = W // RAMP_STEPS
    header = _row(lambda _: BLACK)
    bars = _row(lambda x: BARS[x // bar_w])
    ramps = [_row(lambda x, ch=ch: ramp(x // step_w, ch)) for ch in "rgbw"]
    full = _row(lambda _: WHITE)
    text = [_text_cols(gy) for gy in range(GLYPH_H)]
    buf = bytearray(W * PX)
    for y in range(H):
        if y < BORDER or y >= H - BORDER:
            buf[:] = full
        elif y < BARS_Y0:
            buf[:] = header
            gy = (y - TEXT_Y) // TEXT_SCALE
            if y >= TEXT_Y and gy < GLYPH_H:
                for x in text[gy]:
                    buf[PX * x], buf[PX * x + 1] = WHITE >> BYTE_BITS, WHITE & BYTE_MASK
        elif y < BARS_Y1:
            buf[:] = bars
        else:
            buf[:] = ramps[(y - RAMP_Y0) // RAMP_H]
        yield buf


class Lcd:
    def __init__(self, baud):
        self.spi = SPI(SPI_ID, baudrate=baud, polarity=0, phase=0, sck=Pin(PIN_SCK), mosi=Pin(PIN_MOSI))
        # after SPI(): SPI1 may claim its default RX pin GP12, which is D/C here
        self.dc = Pin(PIN_DC, Pin.OUT, value=0)
        self.cs = Pin(PIN_CS_N, Pin.OUT, value=1)
        self.rst = Pin(PIN_RST_N, Pin.OUT, value=0)

    def cmd(self, c, args=b""):
        self.cs.value(0)
        self.dc.value(0)
        self.spi.write(bytes((c,)))
        if args:
            self.dc.value(1)
            self.spi.write(args)
        self.cs.value(1)

    def init(self):
        time.sleep_ms(RST_LOW_MS)
        self.rst.value(1)
        time.sleep_ms(RST_WAIT_MS)
        self.cmd(CMD_SWRESET)
        time.sleep_ms(SWRESET_MS)
        self.cmd(CMD_SLPOUT)
        time.sleep_ms(SLPOUT_MS)
        self.cmd(CMD_MADCTL, bytes((MADCTL_LANDSCAPE_BGR,)))
        self.cmd(CMD_COLMOD, bytes((COLMOD_RGB565,)))
        self.cmd(CMD_DISPON)

    def window(self, x0, y0, x1, y1):
        self.cmd(CMD_CASET, bytes((x0 >> BYTE_BITS, x0 & BYTE_MASK, x1 >> BYTE_BITS, x1 & BYTE_MASK)))
        self.cmd(CMD_PASET, bytes((y0 >> BYTE_BITS, y0 & BYTE_MASK, y1 >> BYTE_BITS, y1 & BYTE_MASK)))

    def picture(self):
        self.window(0, 0, W - 1, H - 1)
        self.cs.value(0)
        self.dc.value(0)
        self.spi.write(bytes((CMD_RAMWR,)))
        self.dc.value(1)
        for r in rows():
            self.spi.write(r)
        self.cs.value(1)


def run(bitstream=BITSTREAM, baud=BAUD):
    if not 0 < baud <= BAUD_MAX:
        raise ValueError("baud must be 1 .. %d" % BAUD_MAX)
    board.load(bitstream, {PIN_RST_N: 0, PIN_SCK: 0, PIN_MOSI: 0, PIN_DC: 0, PIN_CS_N: 1})
    lcd = Lcd(baud)
    lcd.init()
    t0 = time.ticks_ms()
    lcd.picture()
    print("LCD test picture sent, SPI %.2f MHz, %d ms" % (baud / 1e6, time.ticks_diff(time.ticks_ms(), t0)))
    return lcd
