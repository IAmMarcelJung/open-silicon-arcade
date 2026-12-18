# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# loopsw_run (MicroPython on the board RP2040): loop switch test (README.md). One load of loopsw.bit, then:
#   power-up  the RegFile contents as found (read back through port A) and the loop's edges with them
#   sets      per content set (loopsw_sets.py): write, read back (bit-exact), probe edges/s of BD0, BD1, BD3 (RP2040 PWM
#             counters); the still sets also check the probe path with the inject square wave (positive control)
#   sweep     victim rulers: OFF (loop still), ON (ring_all, or run(on=<set>)), OFF again; per phase the fabric
#             clock steps upward through loopsw_plan.txt (exact clocks, 0.25 % apart), per clock WINS windows:
#             failing windows per tap
# Needs on the Pico: loopsw_map.py, loopsw_decode.py, loopsw_sets.py, loopsw_plan.txt, gf180_board.py,
# bitstreams/loopsw.bit.   import loopsw_run; loopsw_run.run()
# Host: tools/loopsw_read.py <log> <package>/predict.json.
import time
import machine
import rp2
from machine import Pin, UART, mem32
import loopsw_map as lm
import loopsw_decode as ld
import loopsw_sets as ls
import gf180_board as board

BIT = "bitstreams/loopsw.bit"
PLAN_FILE = "loopsw_plan.txt"      # skew_test/tools/gen_plan.py --f-lo 3500000 --f-hi 12400000
PIN_TX = 8             # UART1 TX -> fpga[47] = rx
PIN_UART_RX = 9        # UART1 RX <- fpga[46] = uart_tx
PIN_RST = 10           # -> fpga[45] = rst_n (low = reset; also blocks RegFile writes)
PIN_INJECT = 12        # -> fpga[43] inject (PWM6 A is shared with GP13's counter: PIO instead)
PROBE_PINS = (11, 13)  # <- fpga[44] probe A = BD0, fpga[42] probe B = BD1 (psel 0) / BD3 (psel 1)
PROBE_BITS = (("BD0", "BD1"), ("BD0", "BD3"))   # per psel: what the two probes show
UART_ID = 1
UART_RXBUF = 4096
SYS_DEFAULT = 125_000_000
SAFE_DIV = 40          # 3.125 MHz: control and every tap pass (model); writes, read back, probes
KHZ = 1000
MS = 1000
US = 1_000_000
MHZ = 1e6
WINS = 2               # windows per sweep clock (the stale first one dropped on top)
F_LO = 3_500_000       # sweep range: the whole plan below the control Fmax with the stitched clock map
F_HI = 11_600_000      # (11.66 MHz, README "Bitstream"; the plan reaches 12.4 MHz)
WIN_MARGIN = 3         # timeout = margin x the time the frames take
GATE_MS = 100          # probe counting
SETTLE_MS = 2
RST_MS = 2
INJECT_HZ = (1_000_000, 7_812_500)
INJECT_INFO_HZ = (15_625_000,)     # 32 ns pulses: the probe pad path's limit (osc_test run 2), info only
INJECT_TOL = 0.01
SM_INJECT = 0
PIO_CYCLES = 2
PWM_DUTY = 32768
PWM_BASE = 0x40050000
CLK_SLICE = PWM_BASE               # PWM slice 0 = GP0 (fabric clock)
PWM_DIV, PWM_CC, PWM_TOP = 0x04, 0x0C, 0x10
DIV_ONE = 1 << 4
CC_B_MASK = 0xFFFF0000
IO_BANK0 = 0x40014000
GPIO_CTRL_STRIDE = 8
GPIO_CTRL = 4
FUNC_PWM = 4
SLICE_STRIDE = 0x14
CSR, CTR, TOP = 0x00, 0x08, 0x10
CSR_EN = 1
DIVMODE_RISE = 2 << 4
CTR_MASK = 0xFFFF
TAP_CHARS = ".123456789"


@rp2.asm_pio(set_init=rp2.PIO.OUT_LOW)
def _square():
    set(pins, 1)  # noqa: F821 (PIO assembler)
    set(pins, 0)  # noqa: F821


def plan(f_lo, f_hi):
    """(f, sys, div) from PLAN_FILE within [f_lo, f_hi], one line at a time"""
    with open(PLAN_FILE) as fh:
        for line in fh:
            if line.startswith("#"):
                continue
            khz, n = line.split()
            s, n = int(khz) * KHZ, int(n)
            if f_lo <= s / n <= f_hi:
                yield s / n, s, n


def set_clock(s, n):
    """fabric clock = sys / n exactly (machine.PWM sets the pin up; DIV, TOP, CC here)"""
    if machine.freq() != s:
        machine.freq(s)
    machine.PWM(Pin(board.PIN_CLK), freq=s // n, duty_u16=PWM_DUTY)
    mem32[CLK_SLICE + PWM_DIV] = DIV_ONE
    mem32[CLK_SLICE + PWM_TOP] = n - 1
    mem32[CLK_SLICE + PWM_CC] = (mem32[CLK_SLICE + PWM_CC] & CC_B_MASK) | (n // 2)
    return s / n


class Link:
    """the design at one clock: reset released, UART at clk / BAUD_DIV"""

    def __init__(self, s, n):
        self.rst = Pin(PIN_RST, Pin.OUT, value=0)
        self.f = set_clock(s, n)
        self.uart = UART(UART_ID, baudrate=int(self.f) // lm.BAUD_DIV, tx=Pin(PIN_TX), rx=Pin(PIN_UART_RX),
                         rxbuf=UART_RXBUF)
        time.sleep_ms(RST_MS)
        while self.uart.any():
            self.uart.read()
        self.p = ld.Parser()
        self.crc = self.junk = 0
        self.rst.value(1)

    def win_ms(self, wins):
        clks = (wins + 1) * (lm.WIN_CLKS + lm.N_BYTES * lm.UART_BITS * lm.BAUD_DIV)
        return int(WIN_MARGIN * clks * MS / self.f) + 1

    def frames(self, wins, stale=False):
        """the next `wins` frames (the stale window-0 frame skipped unless stale); one UART read can hold more, the
        rest is dropped: the sweep's fail counts stay within TAP_CHARS"""
        out = []
        t0 = time.ticks_ms()
        limit = self.win_ms(wins)
        while len(out) < wins and time.ticks_diff(time.ticks_ms(), t0) < limit:
            data = self.uart.read()
            if not data:
                time.sleep_ms(1)
                continue
            for kind, v in self.p.feed(data):
                if kind == "frame":
                    if stale or v["seq"] != ld.SEQ_STALE:
                        out.append(v)
                elif kind == "crc":
                    self.crc += 1
                else:
                    self.junk += v
        return out[:wins]

    def write(self, words):
        """write all words -> (ok, frame): ok = a later frame shows the write count stepped and exactly these words"""
        fr = self.frames(1, True)
        if not fr:
            return False, None
        w0 = fr[0]["wcnt"]
        self.uart.write(bytes([lm.CMD_WRITE] + list(words)))
        for _ in range(WIN_MARGIN):
            fr = self.frames(1, True)
            if fr and fr[0]["wcnt"] == (w0 + 1) % ld.WCNT_MOD:
                return fr[0]["ram"] == list(words), fr[0]
        return False, fr[0] if fr else None

    def cfg(self, pen, psel):
        self.uart.write(bytes([lm.CMD_CFG | (lm.CFG_PEN if pen else 0) | (lm.CFG_PSEL if psel else 0)]))
        for _ in range(WIN_MARGIN):
            fr = self.frames(1, True)
            if fr and fr[0]["pen"] == bool(pen) and fr[0]["psel"] == bool(psel):
                return True
        return False

    def close(self):
        self.rst.value(0)


def slice_base(pin):
    return PWM_BASE + ((pin >> 1) & 7) * SLICE_STRIDE


def count(ms):
    """rising edges/s on both probe pins (RP2040 PWM slices, B pin edge mode; pull-downs for the high-Z pads)"""
    bases = [slice_base(p) for p in PROBE_PINS]
    for p, b in zip(PROBE_PINS, bases):
        Pin(p, Pin.IN, Pin.PULL_DOWN)
        mem32[IO_BANK0 + GPIO_CTRL + GPIO_CTRL_STRIDE * p] = FUNC_PWM
        mem32[b + CSR] = 0
        mem32[b + PWM_DIV] = DIV_ONE
        mem32[b + TOP] = CTR_MASK
        mem32[b + CTR] = 0
    tot, last = [0] * len(bases), [0] * len(bases)
    for b in bases:
        mem32[b + CSR] = DIVMODE_RISE | CSR_EN
    t0 = time.ticks_us()
    while True:
        dt = time.ticks_diff(time.ticks_us(), t0)
        for i, b in enumerate(bases):
            c = mem32[b + CTR]
            tot[i] += (c - last[i]) & CTR_MASK
            last[i] = c
        if dt >= ms * MS:
            break
    for b in bases:
        mem32[b + CSR] = 0
    return [x * US // dt for x in tot]


def inject(hz):
    sm = rp2.StateMachine(SM_INJECT, _square, freq=PIO_CYCLES * hz, set_base=Pin(PIN_INJECT))
    sm.active(1)
    time.sleep_ms(SETTLE_MS)
    r = count(GATE_MS)
    sm.active(0)
    Pin(PIN_INJECT, Pin.OUT, value=0)
    return r


def probes(link):
    """edges/s of BD0, BD1, BD3 (probe A twice: averaged)"""
    out = {}
    for psel in (0, 1):
        if not link.cfg(1, psel):
            return None
        time.sleep_ms(SETTLE_MS)
        for name, r in zip(PROBE_BITS[psel], count(GATE_MS)):
            out[name] = out.get(name, 0) + r // (2 if name == "BD0" else 1)
    link.cfg(0, 0)
    return out


def words_hex(ws):
    return "".join("%x" % w for w in ws)


def show_probes(r):
    if r is None:
        return "none (cfg not acknowledged)"
    return " ".join("%s %d/s" % (k, r[k]) for k in ("BD0", "BD1", "BD3"))


def contents(link, name, g, dec):
    ws = ls.words(g, dec)
    ok, fr = link.write(ws)
    got = words_hex(fr["ram"]) if fr else "no frame"
    print("set %s: map %s fill B%d: write %s (read back %s); %s" % (
        name, ",".join(map(str, g)), dec, "ok" if ok else "FAIL", got, show_probes(probes(link) if ok else None)))
    if ok and name in (ls.OFF, "still7"):
        link.cfg(1, 0)
        for hz in INJECT_HZ + INJECT_INFO_HZ:
            r = inject(hz)
            print("  inject %.4f MHz (psel 0): %s%s" % (hz / MHZ, " ".join(
                "%s %d/s %s" % (p, x, "ok" if abs(x - hz) <= INJECT_TOL * hz else "OFF")
                for p, x in zip(PROBE_BITS[0], r)), " (info: pad limit)" if hz in INJECT_INFO_HZ else ""))
        link.cfg(0, 0)
    return ok


def sweep(phase, name, f_lo, f_hi, wins):
    _, g, dec, _ = ls.get(name)
    want = ls.words(g, dec)
    link = Link(SYS_DEFAULT, SAFE_DIV)
    ok, _ = link.write(want)
    print("sweep %s: contents %s write %s; clocks %.3f .. %.3f MHz, %d windows each" % (
        phase, name, "ok" if ok else "FAIL", f_lo / MHZ, f_hi / MHZ, wins))
    for f, s, n in plan(f_lo, f_hi):
        link = Link(s, n)
        frs = link.frames(wins)
        link.close()
        cnt = [[0] * lm.NTAP for _ in lm.RULERS]
        for fr in frs:
            for r in range(len(lm.RULERS)):
                for k, x in enumerate(ld.fails(fr, r)):
                    cnt[r][k] += x
        rb = sum(1 for fr in frs if fr["ram"] != want)
        print("%s f %.4f MHz sys %d/%d frames %d/%d crc %d junk %d rb %d %s" % (
            phase, link.f / MHZ, s // KHZ, n, len(frs), wins, link.crc, link.junk, rb, " ".join(
                "%s %s" % (lm.RULERS[r][0], "".join(TAP_CHARS[min(c, len(TAP_CHARS) - 1)] for c in cnt[r]))
                for r in range(len(lm.RULERS)))))
    link = Link(SYS_DEFAULT, SAFE_DIV)
    fr = link.frames(1)
    print("sweep %s end: contents %s" % (phase, "unchanged" if fr and fr[0]["ram"] == want else "CHANGED " +
                                         (words_hex(fr[0]["ram"]) if fr else "no frame")))
    link.close()


def run(bitstream=BIT, f_lo=F_LO, f_hi=F_HI, wins=WINS, sweeps=True, on=ls.ON):
    """power-up, all sets, then sweeps OFF1 / ON / OFF2 (`on`: the content set of the ON phase)"""
    board.load(bitstream, {PIN_TX: 1, PIN_RST: 0, PIN_INJECT: 0})
    try:
        link = Link(SYS_DEFAULT, SAFE_DIV)
        fr = link.frames(1, True)
        if not fr:
            print("NO FRAMES at %.3f MHz (config / clock / reset / UART pin)" % (link.f / MHZ))
            return
        ws = fr[0]["ram"]
        print("power-up: contents %s (map %s), writes %d; %s" % (
            words_hex(ws), ",".join(map(str, ls.as_map(ws))), fr[0]["wcnt"], show_probes(probes(link))))
        for name, g, dec, _ in ls.SETS:
            contents(link, name, g, dec)
        link.close()
        if sweeps:
            for phase, name in (("OFF1", ls.OFF), ("ON", on), ("OFF2", ls.OFF)):
                sweep(phase, name, f_lo, f_hi, wins)
    finally:
        Pin(PIN_RST, Pin.OUT, value=0)
        machine.freq(SYS_DEFAULT)
        board.set_clock(SYS_DEFAULT // SAFE_DIV)
    print("done")
