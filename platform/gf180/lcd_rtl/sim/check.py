#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""check.py CAP OUTDIR: check a tb_lcd_rtl capture against lcd_rtl_model.py: each segment's (D/C, byte) stream, the
reports (kind, frame number, CRC = model = the Pico table), start-up waits, and the picture an ILI9341 model shows
after each frame (frame 0 = ../../lcd_test/expected.png). Writes OUTDIR/frame<N>.png."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "pico")]
import lcd_rtl_model as m  # noqa: E402
import lcd_rtl_crc as tab  # noqa: E402

EXPECTED = HERE.parents[1] / "lcd_test" / "expected.png"
MAGIC, TRAIL, REPORT_BYTES = 0xA4, 0x5A, 5    # MAGIC | kind
N_WAITS = 3                       # reset -> SWRESET -> SLPOUT -> MADCTL
MADCTL_MV = 0x20


class Lcd:
    """ILI9341 write path: D/C per byte, commands with their argument bytes, RAMWR into the CASET/PASET window."""

    def __init__(self):
        self.cmd, self.args, self.t = None, [], {}
        self.madctl = self.colmod = None
        self.on = False
        self.fb = [[None] * m.W for _ in range(m.H)]
        self.writes = 0

    def byte(self, cyc, dc, b):
        if dc == m.CMD:
            self.finish()
            self.cmd, self.args = b, []
            self.t.setdefault(b, cyc)
            if b == m.CMD_DISPON:
                self.on = True
            elif b == m.CMD_RAMWR:
                self.x, self.y, self.half = self.x0, self.y0, None
        elif self.cmd == m.CMD_RAMWR:
            if self.half is None:
                self.half = b
                return
            assert self.y <= self.y1, "pixel outside the window"
            self.fb[self.y][self.x] = self.half << m.BYTE_BITS | b
            self.writes += 1
            self.half = None
            self.x += 1
            if self.x > self.x1:
                self.x, self.y = self.x0, self.y + 1
        else:
            self.args.append(b)

    def finish(self):
        a = self.args
        if self.cmd == m.CMD_MADCTL:
            self.madctl = a[0]
        elif self.cmd == m.CMD_COLMOD:
            self.colmod = a[0]
        elif self.cmd in (m.CMD_CASET, m.CMD_PASET):
            lo, hi = a[0] << m.BYTE_BITS | a[1], a[2] << m.BYTE_BITS | a[3]
            assert self.madctl & MADCTL_MV and self.colmod == m.COLMOD_RGB565, "window before MADCTL / COLMOD"
            lim = m.W if self.cmd == m.CMD_CASET else m.H
            assert lo <= hi < lim
            if self.cmd == m.CMD_CASET:
                self.x0, self.x1 = lo, hi
            else:
                self.y0, self.y1 = lo, hi
        self.args = []


def main(cap, outdir):
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    wait = 0
    seg, segs, uart, rst = [], [], [], []
    for line in Path(cap).read_text().split("\n"):
        f = line.split()
        if not f:
            continue
        if f[0] == "W":
            wait = int(f[1])
        elif f[0] == "B":
            seg.append((int(f[1]), int(f[2]), int(f[3], 16)))
        elif f[0] == "R":
            rst.append((int(f[1]), int(f[2])))
        elif f[0] == "U":
            uart.append(int(f[2], 16))
            if len(uart) % REPORT_BYTES == 0:
                segs.append(seg)
                seg = []
        elif f[0] == "E":
            assert f[1] == "0", "tb reported errors"
    assert not seg, "%d LCD bytes after the last report" % len(seg)
    assert len(uart) == len(segs) * REPORT_BYTES and len(segs) >= 2, "need the start report and >= 1 frame"

    # reports and streams
    for n, s in enumerate(segs):
        r = uart[n * REPORT_BYTES:(n + 1) * REPORT_BYTES]
        assert r[0] & ~m.KIND_FRAME == MAGIC and r[-1] == TRAIL, ("report framing", n, r)
        kind, fr, c = r[0] & m.KIND_FRAME, r[1], r[2] | r[3] << m.BYTE_BITS
        want = m.start_stream() if n == 0 else m.frame_stream(n - 1)
        got = [(dc, b) for _, dc, b in s]
        if got != want:
            i = next((i for i, (a, b) in enumerate(zip(got, want)) if a != b), min(len(got), len(want)))
            raise AssertionError("segment %d: stream differs at byte %d of %d/%d: %s vs %s" % (
                n, i, len(got), len(want), got[i:i + 4], want[i:i + 4]))
        exp = (m.KIND_START, 0, tab.CRC_START) if n == 0 else (m.KIND_FRAME, (n - 1) % m.FRAME_MOD,
                                                                tab.CRC_FRAME[(n - 1) % m.FRAME_MOD])
        assert (kind, fr, c) == exp, ("report", n, (kind, fr, hex(c)), (exp[0], exp[1], hex(exp[2])))
        assert c == m.crc(got), ("CRC vs stream", n)
        print("segment %d: kind %d frame %d, %d bytes, CRC %04X = model = table" % (n, kind, fr, len(got), c))

    # start-up waits (from the LCD reset release)
    t_rel = next(t for t, lvl in rst if lvl == 1)
    lcd = Lcd()
    first = {}
    for t, dc, b in segs[0]:
        if dc == m.CMD:
            first.setdefault(b, t)
    steps = [t_rel, first[m.CMD_SWRESET], first[m.CMD_SLPOUT], first[m.CMD_MADCTL]]
    for a, b in zip(steps, steps[1:]):
        assert b - a >= wait, ("start-up wait too short", a, b, wait)
    print("start-up: %d waits >= %d clk (clk: %s)" % (N_WAITS, wait, " ".join(str(b - a) for a, b in zip(steps, steps[1:]))))

    # panel picture after each segment
    exp0 = m.read_png(EXPECTED)
    for n, s in enumerate(segs):
        lcd.writes = 0
        for t, dc, b in s:
            lcd.byte(t, dc, b)
        assert lcd.writes == m.W * m.H, ("not one full frame", n, lcd.writes)
        assert lcd.on and (lcd.madctl, lcd.colmod) == (m.MADCTL_LANDSCAPE_BGR, m.COLMOD_RGB565)
        if n == 0:
            assert all(c == 0 for row in lcd.fb for c in row), "clear is not black"
            continue
        fr = n - 1
        assert lcd.fb == m.picture(fr), ("frame differs from the model", fr)
        if fr == 0:
            assert m.rgb(lcd.fb) == exp0, "frame 0 differs from lcd_test expected.png"
        m.write_png(outdir / ("frame%d.png" % fr), lcd.fb)
        print("frame %d: panel picture = model%s" % (fr, " = lcd_test expected.png" if fr == 0 else ""))
    t_frame = [s[-1][0] for s in segs]
    print("clk per frame: %s" % " ".join(str(b - a) for a, b in zip(t_frame, t_frame[1:])))
    print("CHECK PASS")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(*sys.argv[1:])
