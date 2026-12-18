# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# skew_run (MicroPython on the board RP2040): load the skew_test bitstream, then sweep the fabric clock upward in fine
# steps (skew_plan.txt: RP2040 sys clock from its PLL settings / integer PWM divider: exact period; the duty is n//2
# of n, which does not matter here: the design uses rising edges only) and print, per step and pad length, how many
# windows each tap failed. Needs in the Pico's current directory: skew_decode.py, skew_plan.txt and
# platform/gf180/pico/gf180_board.py; the bitstream in bitstreams/.
#   import skew_run; skew_run.run("bitstreams/skew.bit")                 # 2.8 .. 13.3 MHz, 495 clocks, 0.25 % steps
#   skew_run.run("bitstreams/skew.bit", f_lo=7_000_000, f_hi=9_000_000)  # part of the range
#   skew_run.point("bitstreams/skew.bit", 8_000_000, wins=40)           # one clock, more windows
# Host: tools/skew_read.py <log> <package>/predict.json -> per-tap fail clocks, clock ripple fit, per-row skew.
import time
import machine
from machine import Pin, UART, mem32
import skew_decode as sd
import gf180_board as board

PIN_CLK = 0            # fabric clock (PWM)
PIN_UART_TX = 8        # UART1 TX -> fpga[47] (high-Z in skew_test, unused)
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
PLAN_FILE = "skew_plan.txt"       # tools/gen_plan.py output: "sys_khz div" per line, ascending clock
F_LO, F_HI = 2_800_000, 13_300_000
WINS = 6                          # windows per step: WINS / 2 per pad length
WIN_MARGIN = 3                    # timeout = margin x (windows + reset) at the step's clock
SEQ_STALE = 0                     # first frame after reset: carries the sticky bits from before the reset
MS = 1000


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


def measure(s, n, wins):
    """reset the design at sys clock s / n, collect `wins` frames -> (f, frames, crc errors, junk bytes)"""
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
    frames, crc, junk = [], 0, 0
    t0 = time.ticks_ms()
    limit = window_ms(fa, wins)
    while len(frames) < wins and time.ticks_diff(time.ticks_ms(), t0) < limit:
        data = uart.read()
        if not data:
            time.sleep_ms(1)
            continue
        for kind, v in p.feed(data):
            if kind == "frame":
                if v["seq"] == SEQ_STALE:
                    continue                      # sticky flops keep their bits through reset: stale
                frames.append(v)
            elif kind == "crc":
                crc += 1
            else:
                junk += v
    rst.value(0)
    return fa, frames, crc, junk


def report(fa, s, n, frames, crc, junk, wins):
    cnt = [[0] * sd.N_STK, [0] * sd.N_STK]
    nw = [0, 0]
    for fr in frames:
        nw[fr["psel"]] += 1
        for i, x in enumerate(fr["fail"]):
            cnt[fr["psel"]][i] += x
    print("f %.4f MHz sys %d/%d frames %d/%d crc %d junk %d" % (fa / 1e6, s // KHZ, n, len(frames), wins, crc, junk))
    if not frames:
        print("  NO FRAMES (design not running: config / clock / reset / UART pin, or the control logic fails)")
    for ps in range(2):
        if nw[ps]:
            print("  p%d w%d %s" % (ps, nw[ps], sd.fmt_counts(cnt[ps])))


def run(bitstream, f_lo=F_LO, f_hi=F_HI, wins=WINS):
    nsteps = sum(1 for _ in plan(f_lo, f_hi))
    board.load(bitstream, {PIN_RST: 0})
    print("config done: %s; %d clocks %.3f .. %.3f MHz (%s), %d windows each" % (
        bitstream, nsteps, f_lo / 1e6, f_hi / 1e6, PLAN_FILE, wins))
    print("columns: X<col><u|d> = up / down chain, 12 chars = rows Y1..Y12, char = failing windows ('.' = none); "
          "first frame after each reset dropped (stale)")
    try:
        for f, s, n in plan(f_lo, f_hi):
            fa, frames, crc, junk = measure(s, n, wins)
            report(fa, s, n, frames, crc, junk, wins)
    finally:
        machine.freq(SYS_DEFAULT)
    print("sweep done")


def point(bitstream, f, wins=WINS, load=True):
    """one clock (the nearest exact one), `wins` windows"""
    _, s, n = min(plan(f / 2, f * 2), key=lambda x: abs(x[0] - f))
    if load:
        board.load(bitstream, {PIN_RST: 0})
    try:
        fa, frames, crc, junk = measure(s, n, wins)
        report(fa, s, n, frames, crc, junk, wins)
    finally:
        machine.freq(SYS_DEFAULT)
