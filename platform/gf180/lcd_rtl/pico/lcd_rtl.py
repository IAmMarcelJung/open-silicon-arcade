# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# lcd_rtl (MicroPython on the board RP2040): load the LCD RTL test bitstream (Doom's gf_periph drives the ILI9341 on J13
# Bank3), clock the fabric from the PWM, release reset (= LCD reset) and check the fabric's reports on UART1 RX (GP9):
# one after start-up + clear, then one per picture frame, each with the CRC of the bits the fabric put on the LCD wires.
#   import lcd_rtl; lcd_rtl.run()                 # 125 MHz / 22 = 5.68 MHz (Doom's first planned clock), 3 frames
#   lcd_rtl.run(div=16, frames=5)                 # other clock: 125 MHz / div (even div = 50 % duty)
#   lcd_rtl.sweep()                               # 5.68 MHz, then upwards; one line per clock
import time
from machine import Pin, UART
import gf180_board as board
import lcd_rtl_crc as tab

BITSTREAM = "lcd_rtl.bit"
PIN_RST_N = 10                    # cpu_rst_n -> fpga[45], also the LCD reset (as Doom)
PIN_UART_TX = 8                   # UART1 TX -> fpga[47] (high-Z in the design)
PIN_UART_RX = 9                   # UART1 RX <- fpga[46] = uart_tx
UART_ID = 1
UART_RXBUF = 1024
BAUD_DIV = 16                     # lcd_rtl_seq BAUD_DIV
SYS_CLK = 125_000_000
DIV_DOOM = 22                     # 5.68 MHz, Doom's first board clock
SWEEP_DIVS = (22, 20, 18, 16, 14, 12, 10)   # 5.68 6.25 6.94 7.81 8.93 10.42 12.5 MHz; model Fmax 8.30 MHz
FRAMES = 3
RST_MS = 10
MS = 1000

MAGIC, TRAIL, KIND_FRAME = 0xA4, 0x5A, 1  # report: MAGIC | kind, frame, crc lo, crc hi, TRAIL
REP_BYTES = 5
FRAME_MOD = 256
BYTE_BITS = 8
# clk per segment (tb_lcd_rtl): start-up = 3 waits of one picture of pixel steps x 2^WAIT_PRE clk + start-up bytes,
# palette, clear, report; picture frame (+ report)
PIXELS = 320 * 240
WAIT_PRE = 6                      # lcd_rtl_seq WAIT_PRE
N_WAITS = 3
START_REST_CLKS = 3_230_638
START_CLKS = N_WAITS * (PIXELS << WAIT_PRE) + START_REST_CLKS
FRAME_CLKS = 2_996_265
TIMEOUT_MARGIN = 3


def set_clock(div):
    return board.set_clock(SYS_CLK // div)


def _uart(f):
    return UART(UART_ID, baudrate=f // BAUD_DIV, tx=Pin(PIN_UART_TX), rx=Pin(PIN_UART_RX), rxbuf=UART_RXBUF)


class Reports:
    """5-byte reports from the UART byte stream; bytes outside a frame are counted as junk."""

    def __init__(self):
        self.buf = bytearray()
        self.junk = 0

    def feed(self, data):
        out = []
        self.buf += data
        while len(self.buf) >= REP_BYTES:
            b = self.buf
            if b[0] & ~KIND_FRAME == MAGIC and b[REP_BYTES - 1] == TRAIL:
                out.append((b[0] & KIND_FRAME, b[1], b[2] | b[3] << BYTE_BITS))
                self.buf = b[REP_BYTES:]
            else:
                self.junk += 1
                self.buf = b[1:]
        return out


def measure(f, frames=FRAMES, verbose=True):
    """fabric at clock f (already set): reset, start, collect the start report + `frames` frame reports.
    Returns (ok, ms per frame or None, lines)."""
    rst = Pin(PIN_RST_N, Pin.OUT, value=0)
    uart = _uart(f)
    time.sleep_ms(RST_MS)
    while uart.any():
        uart.read()
    rst.value(1)
    t0 = time.ticks_ms()
    limit = TIMEOUT_MARGIN * (START_CLKS + frames * FRAME_CLKS) * MS // f
    p = Reports()
    n, ok, t_frames, lines = 0, True, [], []
    while n <= frames:
        if time.ticks_diff(time.ticks_ms(), t0) > limit:
            lines.append("TIMEOUT after %d of %d reports" % (n, frames + 1))
            ok = False
            break
        data = uart.read()
        if not data:
            time.sleep_ms(1)
            continue
        t = time.ticks_diff(time.ticks_ms(), t0)
        for kind, fr, crc in p.feed(data):
            if n == 0:
                want = (0, 0, tab.CRC_START)
                what = "start-up + clear"
            else:
                want = (KIND_FRAME, (n - 1) % FRAME_MOD, tab.CRC_FRAME[(n - 1) % FRAME_MOD])
                what = "frame %d" % (n - 1)
                t_frames.append(t)
            good = (kind, fr, crc) == want
            ok = ok and good
            res = "OK" if good else "WRONG (kind %d frame %d, want kind %d frame %d CRC %04x)" % (
                kind, fr, want[0], want[1], want[2])
            lines.append("%s: CRC %04x %s, %d ms" % (what, crc, res, t))
            if verbose:
                print("  " + lines[-1])
            n += 1
            if n > frames:
                break
    if p.junk:
        lines.append("%d junk bytes on the UART" % p.junk)
        ok = False
    ms = (t_frames[-1] - t_frames[0]) / (len(t_frames) - 1) if len(t_frames) > 1 else None
    return ok, ms, lines


def _summary(f, ok, ms):
    model = FRAME_CLKS * MS / f
    s = "%s %.3f MHz (SPI %.2f MHz)" % ("PASS" if ok else "FAIL", f / 1e6, f / 2e6)
    if ms:
        s += ": %.0f ms/frame = %.2f fps (clk count: %.0f ms)" % (ms, MS / ms, model)
    return s


def run(div=DIV_DOOM, frames=FRAMES, bitstream=BITSTREAM):
    """load, start at 125 MHz / div, check the start report and `frames` frames; the picture keeps streaming."""
    f = board.load(bitstream, {PIN_RST_N: 0}, SYS_CLK // div)
    print("config done: %s, fabric clock %.3f MHz" % (bitstream, f / 1e6))
    ok, ms, lines = measure(f, frames)
    for line in lines:
        if "CRC" not in line:           # report lines are printed already
            print("  " + line)
    print(_summary(f, ok, ms))
    return ok


def sweep(divs=SWEEP_DIVS, frames=FRAMES, bitstream=BITSTREAM):
    """load once, then per clock: reset (redraws from a cleared panel), check; one line per clock. Ends at Doom's clock."""
    f = board.load(bitstream, {PIN_RST_N: 0}, SYS_CLK // divs[0])
    print("config done: %s" % bitstream)
    res = []
    for div in divs:
        f = set_clock(div)
        ok, ms, lines = measure(f, frames, verbose=False)
        print(_summary(f, ok, ms))
        if not ok:
            for line in lines:
                if "OK," not in line:
                    print("  " + line)
        res.append((f, ok))
    f = set_clock(DIV_DOOM)
    measure(f, 0, verbose=False)
    print("back at %.3f MHz, picture streaming" % (f / 1e6))
    return res
