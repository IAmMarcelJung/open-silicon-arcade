#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""pico_mock.py [FAULT]: run pico/osc_run.py on the host with fake machine / rp2 / gf180_board modules, virtual time
and a fake chip, then check the runner's tallies against the fake chip's own log. Probe behaviour is ILLUSTRATIVE
(README.md, expected output), not a prediction:
  osc_quiet: mul toggles synchronously every SYNC_EVERY clk (registered MULADD state), rf static; nothing with the
             clock stopped; kicks change nothing.
  osc:       while the clock runs both loops move (design-driven block inputs); after every kick end (clock stop,
             pulse, square) each loop keeps running with probability P_RUN[kind] (seeded); a running loop adds
             LOOP_HZ, the square kick adds SQ edges.
  both:      inject pin XORed into the probes: adds its rate.
FAULT (runner must print control FAIL): leak (osc_quiet's mul toggles with the clock stopped)."""
import random
import sys
import time
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "pico"))
import osc_decode as od  # noqa: E402

SYS_CLK = 125_000_000
CONFIG_CLK = 10_000_000
BAUD_DIV = 16
UART_BITS = 10
POLL_US = 15                # virtual time per ticks_us call (count loop)
LOAD_US = 400_000
SYNC_EVERY = 3
LOOP_HZ = {"mul": 9_700_000, "rf": 6_800_000}
P_RUN = {"start": {"mul": 0.0, "rf": 0.6}, "clock": {"mul": 0.8, "rf": 0.6},
         "pulse": {"mul": 0.1, "rf": 0.6}, "square": {"mul": 0.1, "rf": 0.6}}
SEED = 1
LEAK_HZ = 1_000
HALF = 0.5
RANDOM_RISE = 0.25          # rise per clk for a fast irregular signal (random sample per clk)
CTR_MASK = 0xFFFF
PIN_CLK, PIN_KICK, PIN_RST = 0, 8, 10
PROBE_PINS = (11, 13)
PWM_BASE, SLICE_STRIDE, CSR, CTR = 0x40050000, 0x14, 0x00, 0x08
fault = sys.argv[1] if len(sys.argv) > 1 else ""
rng = random.Random(SEED)


class Chip:
    def __init__(self):
        self.us = 0.0
        self.f = 0              # fabric clock, 0 = stopped
        self.bit = ""
        self.up = False         # configured (pads driven)
        self.run = {p: False for p in od.PROBES}
        self.edges = {p: 0.0 for p in od.PROBES}
        self.inject = 0
        self.sq_hz = 0
        self.square = False
        self.kick = 0
        self.first_stop = False
        self.uart = False
        self.log = []           # (bit, kind, {probe: running})
        self.run_from = None    # reset release (us)
        self.uart_from = 0

    def advance(self, us):
        for p in od.PROBES:
            self.edges[p] += self.rate(p) * us / 1e6
        self.us += us

    def osc(self):
        return self.bit == "osc.bit"

    def rate(self, p):
        """raw rising edges per s"""
        if not self.up:
            return 0
        r = self.inject
        if self.osc():
            r += LOOP_HZ[p] if self.run[p] or self.f else 0
            r += self.sq_hz if self.square else 0
        elif p == "mul":
            r += self.f / (2 * SYNC_EVERY) if self.f else (LEAK_HZ if fault == "leak" else 0)
        return r

    def kick_end(self, kind):
        if self.osc():
            self.run = {p: rng.random() < P_RUN[kind][p] for p in od.PROBES}
        self.log.append((self.bit, kind, dict(self.run)))

    def load(self, path):
        self.bit = Path(path).name
        self.up = False
        self.run = {p: False for p in od.PROBES}
        self.run_from = None

    def desync(self):
        self.up = True
        self.f = CONFIG_CLK
        self.first_stop = True

    def stop(self):
        if not self.f:
            return
        self.f = 0
        if self.first_stop:
            self.first_stop = False
            self.kick_end("start")
        elif self.uart:
            self.uart = False
        else:
            self.kick_end("clock")

    def window(self, p):
        """fabric (rise, high) for one window"""
        r = self.rate(p) - self.inject
        if not r:
            return 0, 0
        if not self.osc():
            return round(od.WIN / (2 * SYNC_EVERY)), round(od.WIN / 2)
        return round(RANDOM_RISE * od.WIN), round(HALF * od.WIN)

    def uart_bytes(self):
        if self.run_from is None or not self.f:
            return b""
        win_us = od.WIN * 1e6 / self.f
        tx_us = od.N_FRAME * UART_BITS * BAUD_DIV * 1e6 / self.f
        out = b""
        n = 0
        while True:
            t = self.run_from + (n + 1) * win_us
            if t + tx_us > self.us:
                break
            if t > self.uart_from:
                out += od.encode(n, [self.window(p) for p in od.PROBES])
            n += 1
        self.uart_from = self.us
        return out


chip = Chip()
m = types.ModuleType("machine")


class Pin:
    IN, OUT, PULL_UP, PULL_DOWN = 0, 1, 2, 3

    def __init__(self, n, mode=IN, pull=None, value=None):
        self.n = n
        if n == PIN_CLK and mode == Pin.OUT:
            chip.stop()
        if value is not None:
            self.value(value)

    def value(self, v=None):
        if v is None:
            return 0
        if self.n == PIN_RST:
            chip.run_from = chip.us if v else None
            chip.uart_from = chip.us
        if self.n == PIN_KICK:
            if v and not chip.kick and not chip.f:
                chip.kick_end("pulse")
            chip.kick = v


class PWM:
    def __init__(self, pin, freq, duty_u16):
        assert pin.n == PIN_KICK
        chip.square, chip.sq_hz = True, freq

    def deinit(self):
        chip.square = False
        chip.kick_end("square")


class UART:
    def __init__(self, uid, baudrate, tx, rx, rxbuf):
        assert baudrate == chip.f // BAUD_DIV
        chip.uart = True
        self.buf = b""

    def any(self):
        self.buf += chip.uart_bytes()
        return len(self.buf)

    def read(self):
        self.any()
        b, self.buf = self.buf, b""
        return b or None


class Mem32:
    """PWM slice counters in edge mode: CTR = rising edges since enable"""

    def __init__(self):
        self.start, self.frozen = {}, {}

    def slice_pin(self, addr, reg):
        return next((p for p, q in zip(PROBE_PINS, od.PROBES)
                     if addr == PWM_BASE + ((p >> 1) & 7) * SLICE_STRIDE + reg), None)

    def __setitem__(self, addr, v):
        p = self.slice_pin(addr, CSR)
        if p is None:
            return
        q = od.PROBES[PROBE_PINS.index(p)]
        if v:
            self.start[p] = chip.edges[q]
            self.frozen.pop(p, None)
        elif p in self.start:
            self.frozen[p] = self[addr + CTR]

    def __getitem__(self, addr):
        p = self.slice_pin(addr, CTR)
        if p is None:
            return 0
        if p in self.frozen:
            return self.frozen[p]
        return int(chip.edges[od.PROBES[PROBE_PINS.index(p)]] - self.start[p]) & CTR_MASK


m.Pin, m.PWM, m.UART, m.mem32 = Pin, PWM, UART, Mem32()
sys.modules["machine"] = m


class StateMachine:
    def __init__(self, sm, prog, freq, set_base):
        self.hz = freq // 2

    def active(self, v):
        chip.inject = self.hz if v else 0


rp2 = types.ModuleType("rp2")
rp2.PIO = types.SimpleNamespace(OUT_LOW=0)
rp2.asm_pio = lambda **kw: (lambda f: f)
rp2.StateMachine = StateMachine
sys.modules["rp2"] = rp2
b = types.ModuleType("gf180_board")
b.PIN_CLK = PIN_CLK


def set_clock(f):
    chip.f = SYS_CLK // round(SYS_CLK / f)
    return chip.f


def load(path, hold, clk=CONFIG_CLK, before=None):
    chip.load(path)
    if before:
        before()
    chip.advance(LOAD_US)
    chip.desync()
    return set_clock(clk)


b.load, b.set_clock = load, set_clock
sys.modules["gf180_board"] = b


def ticks_us():
    chip.advance(POLL_US)
    return int(chip.us)


time.ticks_us = ticks_us
time.ticks_ms = lambda: int(chip.us // 1000)
time.ticks_diff = lambda a, b: a - b
time.sleep_ms = lambda ms: chip.advance(ms * 1000)
time.sleep_us = lambda us: chip.advance(us)
import osc_run  # noqa: E402

s = osc_run.run()
ok = True
for bit, st in s.items():
    want = {k: {p: 0 for p in od.PROBES} for k in P_RUN}
    inj = {p: 0 for p in od.PROBES}
    for bb, kind, run in chip.log:
        if bb != bit:
            continue
        for p in od.PROBES:
            want[kind][p] += run[p]
            inj[p] += len(osc_run.INJECT_HZ) * (kind == "start" and not run[p])
    if fault == "leak" and bit == "osc_quiet.bit":
        continue
    for k in P_RUN:
        ok &= st[k] == want[k]
    ok &= st["inject"] == inj
    print("mock log %s: %s, inject exact %s" % (bit, ", ".join("%s %s" % (k, want[k]) for k in P_RUN), inj))
q = s["osc_quiet.bit"]
ctl = not any(q[k][p] for k in P_RUN for p in od.PROBES)
ok &= ctl == (fault != "leak")
print("MOCK %s (virtual run time %d s)" % ("PASS" if ok else "FAIL", chip.us / 1e6))
sys.exit(0 if ok else 1)
