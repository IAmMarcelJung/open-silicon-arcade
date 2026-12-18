#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""pico_mock.py [OUT.png]: run pico/lcd_test.py (with platform/gf180/pico/gf180_board.py) on the host with fake machine
modules and an ILI9341 model on the pass-through wires; checks pins held during the load, the reset / start-up order
and delays, Doom's MADCTL / COLMOD and a full frame. OUT.png = the picture the panel should show (README.md)."""
import os
import struct
import sys
import tempfile
import time
import types
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "pico"), str(HERE.parent / "pico")]
RST_N, SCK, MOSI, DC, CS_N = 8, 10, 11, 12, 13
SPI1_DEFAULT_MISO = 12            # MicroPython may claim it on SPI(1) without miso=
CONFIG_SPI = 0
HOLD = {RST_N: 0, SCK: 0, MOSI: 0, DC: 0, CS_N: 1}
W, H = 320, 240
CMD_SWRESET, CMD_SLPOUT, CMD_DISPON = 0x01, 0x11, 0x29
CMD_CASET, CMD_PASET, CMD_RAMWR = 0x2A, 0x2B, 0x2C
CMD_MADCTL, CMD_COLMOD = 0x36, 0x3A
MADCTL_MV = 0x20
DOOM_MADCTL, DOOM_COLMOD = 0x28, 0x55
RST_LOW_MS = 1                    # >= 10 us
RST_TO_CMD_MS = 120               # ILI9341: reset release -> commands (sleep out after reset)
SWRESET_TO_SLPOUT_MS = 120
SLPOUT_TO_CMD_MS = 5
BITSTREAM = bytes(range(64))


class Clock:
    ms = 0


def sleep_ms(t):
    Clock.ms += t


class Lcd:
    """ILI9341, write-only 4-wire SPI: D/C sampled per byte, CS low frames a command + its data."""

    def __init__(self):
        self.reset_at = self.low_at = self.cmd = None
        self.madctl = self.colmod = None
        self.t_swreset = self.t_slpout = None
        self.on = False
        self.args = []
        self.fb = [[None] * W for _ in range(H)]
        self.writes = 0

    def reset(self, level):
        if not level:
            self.low_at = Clock.ms
        else:
            assert self.low_at is not None and Clock.ms - self.low_at >= RST_LOW_MS, "reset pulse too short"
            self.reset_at = Clock.ms

    def byte(self, b):
        assert self.reset_at is not None, "byte before the hardware reset was released"
        assert Clock.ms - self.reset_at >= RST_TO_CMD_MS, "command too soon after reset"
        if Pin.state[DC] == 0:
            self.finish()
            self.cmd, self.args = b, []
            if b == CMD_SWRESET:
                self.t_swreset = Clock.ms
            elif b == CMD_SLPOUT:
                assert self.t_swreset is not None and Clock.ms - self.t_swreset >= SWRESET_TO_SLPOUT_MS
                self.t_slpout = Clock.ms
            elif b == CMD_DISPON:
                self.on = True
            elif b == CMD_RAMWR:
                self.x, self.y, self.half = self.x0, self.y0, None
            if b not in (CMD_SWRESET, CMD_SLPOUT):
                assert self.t_slpout is not None and Clock.ms - self.t_slpout >= SLPOUT_TO_CMD_MS, hex(b)
        elif self.cmd == CMD_RAMWR:
            if self.half is None:
                self.half = b
                return
            assert self.y <= self.y1, "pixel outside the window"
            self.fb[self.y][self.x] = self.half << 8 | b
            self.writes += 1
            self.half = None
            self.x += 1
            if self.x > self.x1:
                self.x, self.y = self.x0, self.y + 1
        else:
            self.args.append(b)

    def finish(self):
        a = self.args
        if self.cmd == CMD_MADCTL:
            self.madctl = a[0]
        elif self.cmd == CMD_COLMOD:
            self.colmod = a[0]
        elif self.cmd in (CMD_CASET, CMD_PASET):
            lo, hi = a[0] << 8 | a[1], a[2] << 8 | a[3]
            if self.cmd == CMD_CASET:
                self.x0, self.x1 = lo, hi
            else:
                self.y0, self.y1 = lo, hi
            cols = W if self.madctl & MADCTL_MV else H
            assert lo <= hi < (cols if self.cmd == CMD_CASET else W + H - cols)
        self.args = []


class Pin:
    IN, OUT = 0, 1
    state, func = {}, {}

    def __init__(self, n, mode=None, value=None):
        self.n = n
        if mode is not None:
            Pin.func[n] = "gpio"
        if value is not None:
            self.value(value)

    def value(self, v=None):
        if v is None:
            return 0                                  # fpga_busy low
        Pin.state[self.n] = v
        if self.n == RST_N and configured:
            lcd.reset(v)


class SPI:
    MSB = 0

    def __init__(self, i, sck=None, mosi=None, miso=None, **k):
        self.i = i
        if i != CONFIG_SPI:
            assert (sck.n, mosi.n) == (SCK, MOSI)
            Pin.func[SCK] = Pin.func[MOSI] = "spi"
            if miso is None:
                Pin.func[SPI1_DEFAULT_MISO] = "spi"

    def write(self, d):
        global configured
        if self.i == CONFIG_SPI:
            for p, v in HOLD.items():
                assert Pin.state.get(p) == v and Pin.func.get(p) == "gpio", ("pin not held during load", p)
            assert d == BITSTREAM
            configured = True
            return
        assert Pin.func[DC] == "gpio", "D/C pin still claimed by SPI"
        if Pin.state[CS_N] == 0:
            for b in bytes(d):
                lcd.byte(b)


class PWM:
    last = 0

    def __init__(self, pin, freq, duty_u16):
        PWM.last = freq

    def freq(self):
        return PWM.last


def png(path, fb):
    raw = bytearray()
    for row in fb:
        raw.append(0)
        for c in row:
            r, g, b = c >> 11, c >> 5 & 0x3F, c & 0x1F
            raw += bytes((r << 3 | r >> 2, g << 2 | g >> 4, b << 3 | b >> 2))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)) +
                           chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


m = types.ModuleType("machine")
m.Pin, m.SPI, m.PWM = Pin, SPI, PWM
sys.modules["machine"] = m
time.sleep_ms = sleep_ms
time.ticks_ms = lambda: Clock.ms
time.ticks_diff = lambda a, b: a - b
sys.dont_write_bytecode = True
import lcd_test as t  # noqa: E402

out = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else None
tmp = tempfile.TemporaryDirectory()
os.chdir(tmp.name)
Path(t.BITSTREAM).write_bytes(BITSTREAM)

for baud in (t.BAUD, t.BAUD_SLOW):
    configured, lcd = False, Lcd()
    Pin.state.clear()
    Pin.func.clear()
    t.run(baud=baud)
    assert configured and lcd.on and (lcd.madctl, lcd.colmod) == (DOOM_MADCTL, DOOM_COLMOD)
    assert lcd.writes == W * H and all(c is not None for row in lcd.fb for c in row), "not one full frame"
for bad in (0, t.BAUD_MAX + 1):
    try:
        t.run(baud=bad)
        raise AssertionError("baud %d accepted" % bad)
    except ValueError:
        pass

fb = lcd.fb
mid = (t.BARS_Y0 + t.BARS_Y1) // 2
bar_w = W // len(t.BARS)
assert [fb[mid][i * bar_w + bar_w // 2] for i in range(len(t.BARS))] == list(t.BARS), "bars"
for y, x in ((0, 0), (H - 1, W - 1), (0, W - 1), (H - 1, 0), (mid, W - 1)):
    assert fb[y][x] == t.WHITE, ("border", x, y)
assert fb[t.TEXT_Y][t.TEXT_X] == t.WHITE, "top-left pixel of the T"
assert fb[t.TEXT_Y + t.TEXT_SCALE][t.TEXT_X] == t.BLACK, "T stem is in the middle"
step_w = W // t.RAMP_STEPS
for i, ch in enumerate("rgbw"):
    y = t.RAMP_Y0 + i * t.RAMP_H + t.RAMP_H // 2
    v = [fb[y][s * step_w + step_w // 2] for s in range(t.RAMP_STEPS)]
    assert v[0] == t.BLACK and v == sorted(v) and len(set(v)) == t.RAMP_STEPS, ("ramp", ch)
    assert v[-1] == {"r": t.RED, "g": t.GREEN, "b": t.BLUE, "w": t.WHITE}[ch], ("ramp end", ch)
if out:
    png(out, fb)
print("MOCK PASS" + (" (picture: %s)" % out if out else ""))
