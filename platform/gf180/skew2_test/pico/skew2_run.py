# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# skew2_run (MicroPython on the board RP2040): load the skew2_test bitstream (skew2.bit = v2, skew2b.bit = v2b: the
# mode table follows the file name), then sweep the fabric clock upward in
# fine steps (skew_plan.txt from ../skew_test: RP2040 sys clock from its PLL settings / integer PWM divider: exact
# period; the duty does not matter, the design uses rising edges only) and print, per clock and window mode, how many
# windows each tap failed and the ring edge count. The design cycles its N_MODES window modes by itself (mode 0
# after reset). Needs in the Pico's current directory: skew2_decode.py, skew_plan.txt and
# platform/gf180/pico/gf180_board.py; the bitstream in bitstreams/.
#   import skew2_run; skew2_run.run("bitstreams/skew2.bit")                 # 2.8 .. 13.3 MHz, 495 clocks
#   skew2_run.run("bitstreams/skew2.bit", f_lo=7_000_000, f_hi=9_000_000)  # part of the range
#   skew2_run.point("bitstreams/skew2.bit", 8_000_000, cycles=10)          # one clock, more windows per mode
#   skew2_run.bands("bitstreams/skew2b.bit")                               # chip 1 band clocks, BAND_CYCLES each
# Host: tools/skew2_read.py <log> <package>/predict.json.
import time
import machine
from machine import Pin, UART, mem32
import skew2_decode as sd
import gf180_board as board

PIN_CLK = 0            # fabric clock (PWM)
PIN_UART_TX = 8        # UART1 TX -> fpga[47] (high-Z in skew2_test, unused)
PIN_UART_RX = 9        # UART1 RX <- fpga[46] = uart_tx
PIN_RST = 10           # -> fpga[45] = rst_n (low = reset)
UART_ID = 1
UART_RXBUF = 4096
PWM_DUTY = 32768       # machine.PWM setup only (set_clock writes TOP and CC)
PWM_BASE = 0x40050000  # RP2040 PWM slice 0 = GP0 (channel A)
PWM_DIV, PWM_CC, PWM_TOP = 0x04, 0x0C, 0x10
DIV_ONE = 1 << 4       # integer divider 1 (4 fraction bits)
CC_B_MASK = 0xFFFF0000
RST_MS = 5
SYS_DEFAULT = 125_000_000
KHZ = 1000
PLAN_FILE = "skew_plan.txt"       # ../skew_test/tools/gen_plan.py output: "sys_khz div" per line, ascending clock
F_LO, F_HI = 2_800_000, 13_300_000
CYCLES = 1                        # windows per mode and clock
FRAME_CAP = 4                     # stop after FRAME_CAP x the wanted frames even if a mode is still missing
WIN_MARGIN = 3                    # timeout = margin x (capped frames + reset) at the step's clock
SEQ_STALE = 0                     # first frame after reset: carries the sticky bits from before the reset
READ_FRAMES = 2                   # UART read size in frames: bounded heap when frames arrive faster than decoded
MS = 1000
# chip 1 whole-chain band clocks (skew2 runs 1 + 2, band check a / b) + one clean control (5.7000), exact plan clocks
BAND_CLOCKS = (4_246_154, 4_446_429, 4_666_667, 4_925_926, 5_200_000, 5_391_304, 5_700_000, 5_764_706)
BAND_CYCLES = 20


def plan(f_lo=F_LO, f_hi=F_HI):
    """yields (f, sys, div) from PLAN_FILE in [f_lo, f_hi], one line at a time (the Pico heap holds no full list)"""
    with open(PLAN_FILE) as fh:
        for line in fh:
            if line.startswith("#"):
                continue
            khz, n = line.split()
            s = int(khz) * KHZ
            n = int(n)
            if f_lo <= s / n <= f_hi:
                yield s / n, s, n


def set_clock(s, n):
    """fabric clock = sys / n exactly, high n // 2 of n sys clocks (machine.PWM sets the pin up; DIV, TOP, CC here)"""
    machine.PWM(Pin(PIN_CLK), freq=s // n, duty_u16=PWM_DUTY)
    mem32[PWM_BASE + PWM_DIV] = DIV_ONE
    mem32[PWM_BASE + PWM_TOP] = n - 1
    mem32[PWM_BASE + PWM_CC] = (mem32[PWM_BASE + PWM_CC] & CC_B_MASK) | (n // 2)
    return s / n


def window_ms(f, wins):
    clks = (wins + 1) * (sd.WIN_CLKS + sd.N_BYTES * sd.UART_BITS * sd.BAUD_DIV)
    return int(WIN_MARGIN * clks * MS / f) + RST_MS + 1


def measure(s, n, cycles):
    """reset the design at sys clock s / n, read frames until every mode has `cycles` windows (or FRAME_CAP x the
    frames, or the timeout) -> (f, acc, frames, crc errors, junk bytes); acc[mode] = [windows, edge count sum, per-tap
    failing windows] (counted on the fly). Small reads, stop at once: above ~5 MHz frames come faster than decoded."""
    wins = cycles * sd.N_MODES
    cap = FRAME_CAP * wins
    rst = Pin(PIN_RST, Pin.OUT, value=0)
    if machine.freq() != s:
        machine.freq(s)
    fa = set_clock(s, n)
    uart = UART(UART_ID, baudrate=int(fa) // sd.BAUD_DIV, tx=Pin(PIN_UART_TX), rx=Pin(PIN_UART_RX), rxbuf=UART_RXBUF)
    time.sleep_ms(RST_MS)
    while uart.any():
        uart.read()
    rst.value(1)
    p = sd.Parser()
    acc = [[0, 0, [0] * sd.N_TAPS] for _ in range(sd.N_MODES)]
    nfr, crc, junk, short = 0, 0, 0, sd.N_MODES
    stale = True                                  # only the first frame (seq wraps every 16 frames)
    t0 = time.ticks_ms()
    limit = window_ms(fa, cap)
    while short and nfr < cap and time.ticks_diff(time.ticks_ms(), t0) < limit:
        data = uart.read(READ_FRAMES * sd.N_BYTES)
        if not data:
            time.sleep_ms(1)
            continue
        for kind, v in p.feed(data):
            if kind == "frame":
                first, stale = stale, False
                if (first and v["seq"] == SEQ_STALE) or v["mode"] >= sd.N_MODES:
                    continue                      # sticky flops keep their bits through reset: stale
                a = acc[v["mode"]]
                a[0] += 1
                a[1] += v["cnt"]
                for i, x in enumerate(v["fail"]):
                    a[2][i] += x
                nfr += 1
                if a[0] == cycles:
                    short -= 1
                if not short or nfr >= cap:
                    break
            elif kind == "crc":
                crc += 1
            else:
                junk += v
    rst.value(0)
    return fa, acc, nfr, crc, junk


def report(fa, s, n, acc, nfr, crc, junk, wins):
    """one header line, then per mode seen: m<mode> <tag> w<windows> n<edge count sum> <active chains' tap counts>"""
    print("f %.4f MHz sys %d/%d frames %d/%d crc %d junk %d" % (fa / 1e6, s // KHZ, n, nfr, wins, crc, junk))
    if not nfr:
        print("  NO FRAMES (design not running: config / clock / reset / UART pin, or the control logic fails)")
        return
    for m in range(sd.N_MODES):
        w, ne, cnt = acc[m]
        if not w:
            continue
        tag, act, _ = sd.MODES[m]
        print("  m%d %s w%d n%d %s" % (m, tag, w, ne, " ".join(sd.fmt_chain(cnt, ch) for ch in act)))


def run(bitstream, f_lo=F_LO, f_hi=F_HI, cycles=CYCLES):
    sd.set_variant(sd.variant_of(bitstream))
    nsteps = sum(1 for _ in plan(f_lo, f_hi))
    board.load(bitstream, {PIN_RST: 0})
    print("config done: %s; %d clocks %.3f .. %.3f MHz (%s), %d window(s) per mode, %d modes (%s)" % (
        bitstream, nsteps, f_lo / 1e6, f_hi / 1e6, PLAN_FILE, cycles, sd.N_MODES, sd.VARIANT))
    print("per mode: m<mode> <tag> w<windows> n<ring edges, sum over the windows> then X<col><u|d> = up / down chain, "
          "12 chars = rows Y1..Y12, char = failing windows ('.' = none, '_' = no tap); acc %d clk per window; "
          "first frame after each reset dropped (stale)" % sd.ACC_CLKS)
    try:
        for _, s, n in plan(f_lo, f_hi):
            fa, acc, nfr, crc, junk = measure(s, n, cycles)
            report(fa, s, n, acc, nfr, crc, junk, cycles * sd.N_MODES)
    finally:
        machine.freq(SYS_DEFAULT)
    print("sweep done")


def point(bitstream, f, cycles=CYCLES, load=True):
    """one clock (the nearest exact one), `cycles` windows per mode"""
    sd.set_variant(sd.variant_of(bitstream))
    _, s, n = min(plan(f / 2, f * 2), key=lambda x: abs(x[0] - f))
    if load:
        board.load(bitstream, {PIN_RST: 0})
    try:
        fa, acc, nfr, crc, junk = measure(s, n, cycles)
        report(fa, s, n, acc, nfr, crc, junk, cycles * sd.N_MODES)
    finally:
        machine.freq(SYS_DEFAULT)


def bands(bitstream, clocks=BAND_CLOCKS, cycles=BAND_CYCLES):
    """the band clocks only, `cycles` windows per mode each (one load)"""
    sd.set_variant(sd.variant_of(bitstream))
    board.load(bitstream, {PIN_RST: 0})
    print("config done: %s; band clocks %s MHz, %d window(s) per mode, %d modes (%s)" % (
        bitstream, " ".join("%.4f" % (f / 1e6) for f in clocks), cycles, sd.N_MODES, sd.VARIANT))
    for f in clocks:
        point(bitstream, f, cycles, load=False)
    print("bands done")
