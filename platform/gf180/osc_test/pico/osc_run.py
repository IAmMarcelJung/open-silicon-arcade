# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# osc_run (MicroPython on the board RP2040): unused-block oscillation test (README.md). Loads osc_quiet.bit (control:
# unused-block outputs registered) and osc.bit (loops kept) LOADS times each. Probe edges are counted by RP2040 PWM
# slices (edge mode). Per load, with the fabric clock stopped unless noted:
#   start   edges from the end of configuration on (counters armed before the load), then 0-1 / -10 / -100 ms
#   inject  positive control: PIO square wave on the inject pin, XORed into both probes: edges/s = INJECT_HZ exactly
#           while the loops are still; INJECT_INFO_HZ printed only (the pad path's limit)
#   KICKS episodes: clock kick (RUN_MS at CLK_KICK_DIV: design inputs of the blocks + LFSR move), pulse kick (KICK_US on
#           the kick pin: the LFSR's kick LUTs drive their block inputs), square kick (SQ_HZ for SQ_MS); after each kick
#           SETTLE_MS, then GATE_MS counted: edges = self-sustaining after the kick
#   clocked RUN_DIVS clocks: edges + the fabric's own counters (UART frames)
# Needs on the Pico: osc_decode.py, platform/gf180/pico/gf180_board.py, bitstreams/osc.bit + bitstreams/osc_quiet.bit.
#   import osc_run; osc_run.run()
import time
import rp2
from machine import Pin, PWM, UART, mem32
import osc_decode as od
import gf180_board as board

DIR = "bitstreams/"
VARIANTS = ("osc_quiet.bit", "osc.bit")
PIN_KICK = 8           # -> fpga[47] kick; UART1 needs a TX pin at init: re-claimed right after
PIN_UART_RX = 9        # UART1 RX <- fpga[46] = uart_tx
PIN_RST = 10           # -> fpga[45] = rst_n (low = reset)
PIN_INJECT = 12        # -> fpga[43] inject (PWM6 A, shared with PROBE_PINS[1]: PIO instead)
PROBE_PINS = (11, 13)  # <- fpga[44] mul_gp (PWM5 B), fpga[42] rf_gp (PWM6 B); order = od.PROBES
UART_ID = 1
BAUD_DIV = 16          # osc_test BAUD_DIV
UART_RXBUF = 8192
SYS_CLK = 125_000_000
RUN_DIVS = (124, 32)   # 1.01 MHz, 3.91 MHz (nextpnr 6.2 MHz); even: 50 % duty
CLK_KICK_DIV = 124
LOADS = 20
KICKS = 5
START_MS = (1, 10, 100)
INJECT_HZ = (1_000_000, 7_812_500)  # judged: exact within INJECT_TOL
INJECT_INFO_HZ = (15_625_000,)       # info only: board run 2 read 0.96x in 3/20 osc_quiet loads (pad-path limit)
INJECT_TOL = 0.01      # relative
SM_INJECT = 0
PIO_CYCLES = 2         # per square-wave period (set 1, set 0)
RUN_MS = 20
KICK_US = 100
SQ_HZ = 1000
SQ_MS = 100
SQ_DUTY = 32768        # 50 %
SETTLE_MS = 1
GATE_MS = 100
CLOCKED_MS = 250
RST_MS = 10
US = 1_000_000
MS = 1000
MHZ = 1e6
PCT = 100
# RP2040 registers
IO_BANK0 = 0x40014000
GPIO_CTRL_STRIDE = 8
GPIO_CTRL = 4
FUNC_PWM = 4
PWM_BASE = 0x40050000
SLICE_STRIDE = 0x14
CSR, DIV, CTR, TOP = 0x00, 0x04, 0x08, 0x10
CSR_EN = 1
DIVMODE_RISE = 2 << 4  # count rising edges of the B pin
DIV_ONE = 1 << 4       # INT = 1, FRAC = 0
CTR_MASK = 0xFFFF      # TOP: wrap at 65535, polled well within (> 1 ms at SYS_CLK / 2)


@rp2.asm_pio(set_init=rp2.PIO.OUT_LOW)
def _square():
    set(pins, 1)  # noqa: F821 (PIO assembler)
    set(pins, 0)  # noqa: F821


def slice_base(pin):
    return PWM_BASE + ((pin >> 1) & 7) * SLICE_STRIDE


class Counter:
    """rising edges on both probe pins since construction (pull-downs: 0 while the pads are high-Z)"""

    def __init__(self):
        self.bases = [slice_base(p) for p in PROBE_PINS]
        for p, b in zip(PROBE_PINS, self.bases):
            Pin(p, Pin.IN, Pin.PULL_DOWN)
            mem32[IO_BANK0 + GPIO_CTRL + GPIO_CTRL_STRIDE * p] = FUNC_PWM
            mem32[b + CSR] = 0
            mem32[b + DIV] = DIV_ONE
            mem32[b + TOP] = CTR_MASK
            mem32[b + CTR] = 0
        self.tot = [0] * len(self.bases)
        self.last = [0] * len(self.bases)
        for b in self.bases:
            mem32[b + CSR] = DIVMODE_RISE | CSR_EN
        self.t0 = time.ticks_us()

    def poll(self):
        for i, b in enumerate(self.bases):
            c = mem32[b + CTR]
            self.tot[i] += (c - self.last[i]) & CTR_MASK
            self.last[i] = c
        return list(self.tot)

    def until(self, ms):
        """poll until ms after construction -> (counts, elapsed us)"""
        while True:
            dt = time.ticks_diff(time.ticks_us(), self.t0)
            n = self.poll()
            if dt >= ms * MS:
                return n, dt

    def stop(self):
        for b in self.bases:
            mem32[b + CSR] = 0


def count(ms):
    c = Counter()
    n, dt = c.until(ms)
    c.stop()
    return n, dt


def stop_clock():
    Pin(board.PIN_CLK, Pin.OUT, value=0)


def yn(n):
    return "YES" if n else "no"


def read_frames(uart):
    p = od.Parser()
    frames, junk = [], 0
    while uart.any():
        for e in p.feed(uart.read()):
            if e[0] == "frame":
                frames.append(e[1])
            else:
                junk += e[1]
    return frames, junk


def start(bit):
    """load with the counters armed -> {probe: edges from config end until the clock stops}, [(counts, us)] stopped"""
    ctr = []
    board.load(DIR + bit, {PIN_KICK: 0, PIN_RST: 0, PIN_INJECT: 0}, before=lambda: ctr.append(Counter()))
    stop_clock()
    first = ctr[0].poll()
    ctr[0].stop()
    c = Counter()
    wins = [c.until(ms) for ms in START_MS]
    c.stop()
    return first, wins


def inject(hz):
    """edges/s per probe with the inject pin toggling at hz"""
    sm = rp2.StateMachine(SM_INJECT, _square, freq=PIO_CYCLES * hz, set_base=Pin(PIN_INJECT))
    sm.active(1)
    time.sleep_ms(SETTLE_MS)
    n, dt = count(GATE_MS)
    sm.active(0)
    Pin(PIN_INJECT, Pin.OUT, value=0)
    return [x * US // dt for x in n]


def episode():
    """one clock / pulse / square kick -> {name: edges per probe in GATE_MS after it}, square-driven edges/s"""
    kick = Pin(PIN_KICK, Pin.OUT, value=0)
    out = {}
    Pin(PIN_RST, Pin.OUT, value=1)         # LFSR runs: the next pulse kicks another input subset
    board.set_clock(SYS_CLK // CLK_KICK_DIV)
    time.sleep_ms(RUN_MS)
    stop_clock()
    time.sleep_ms(SETTLE_MS)
    out["clock"] = count(GATE_MS)[0]
    kick.value(1)
    time.sleep_us(KICK_US)
    kick.value(0)
    time.sleep_ms(SETTLE_MS)
    out["pulse"] = count(GATE_MS)[0]
    pwm = PWM(Pin(PIN_KICK), freq=SQ_HZ, duty_u16=SQ_DUTY)
    n, dt = count(SQ_MS)
    pwm.deinit()
    Pin(PIN_KICK, Pin.OUT, value=0)
    time.sleep_ms(SETTLE_MS)
    out["square"] = count(GATE_MS)[0]
    return out, [x * US // dt for x in n]


def clocked(div):
    """fabric clock running -> {probe: (pico edges/s, fabric rise/s, mean high share)}, frame info"""
    rst = Pin(PIN_RST, Pin.OUT, value=0)
    f = board.set_clock(SYS_CLK // div)
    Pin(PIN_UART_RX, Pin.IN, Pin.PULL_UP)
    uart = UART(UART_ID, baudrate=f // BAUD_DIV, tx=Pin(PIN_KICK), rx=Pin(PIN_UART_RX), rxbuf=UART_RXBUF)
    Pin(PIN_KICK, Pin.OUT, value=0)
    time.sleep_ms(RST_MS)
    while uart.any():
        uart.read()
    rst.value(1)
    n, dt = count(CLOCKED_MS)           # frames pile up in the UART buffer meanwhile
    frames, junk = read_frames(uart)
    frames = frames[1:]                 # first window starts at reset release, not at a window edge
    bad = sum(1 for fr in frames if not od.frame_ok(fr))
    out = {}
    for i, p in enumerate(od.PROBES):
        rise = sum(fr[p][0] for fr in frames)
        high = sum(fr[p][1] for fr in frames)
        k = len(frames) or 1
        out[p] = (n[i] * US // dt, rise * f // (k * od.WIN), high / (k * od.WIN))
    info = "%.2f MHz, %d frames, %d seq breaks, %d bad, %d junk B" % (f / MHZ, len(frames), od.seq_breaks(frames),
                                                                    bad, junk)
    rst.value(0)
    stop_clock()
    return out, info


def cols(vals, fmt):
    return " | ".join(fmt % (p, v) for p, v in zip(od.PROBES, vals))


def one_load(bit, st):
    """measure one load; adds to the tallies st"""
    first, wins = start(bit)
    print("  start: config end until clock stop %s; clock stopped %s" % (
        cols(first, "%s %d"), ", ".join("0-%d ms %s" % (ms, cols(n, "%s %d")) for ms, (n, _) in zip(START_MS, wins))))
    for i, p in enumerate(od.PROBES):
        st["start"][p] += wins[-1][0][i] > 0
    for hz in INJECT_HZ + INJECT_INFO_HZ:
        r = inject(hz)
        ok = [abs(x - hz) <= INJECT_TOL * hz for x in r]
        info = hz in INJECT_INFO_HZ
        print("  inject %6.3f MHz%s: %s" % (hz / MHZ, " (info)" if info else "", " | ".join(
            "%s %9d edges/s x%.3f %s" % (p, x, x / hz, "ok" if o else "OFF") for p, x, o in zip(od.PROBES, r, ok))))
        for p, o in zip(od.PROBES, ok):
            st["inject_info" if info else "inject"][p] += o
    st["injects"] += len(INJECT_HZ)
    for e in range(KICKS):
        res, drv = episode()
        print("  kick %d: self-sustaining after the kick: %s | square-driven %s" % (e + 1, ", ".join(
            "%s %s" % (k, cols([yn(x) for x in n], "%s %s")) for k, n in res.items()), cols(drv, "%s %d/s")))
        for k, n in res.items():
            for p, x in zip(od.PROBES, n):
                st[k][p] += x > 0
    st["kicks"] += KICKS
    for div in RUN_DIVS:
        res, info = clocked(div)
        print("  %-46s | %s" % (info, " | ".join("%s %9d edges/s, fabric %8d rise/s high %3d %%" % (
            p, res[p][0], res[p][1], round(res[p][2] * PCT)) for p in od.PROBES)))


def tally(st, key, n):
    return ", ".join("%s %d/%d" % (p, st[key][p], n) for p in od.PROBES)


def run(loads=LOADS):
    summary = {}
    for bit in VARIANTS:
        st = {k: {p: 0 for p in od.PROBES} for k in ("start", "inject", "inject_info", "clock", "pulse", "square")}
        st["kicks"] = st["injects"] = 0
        for k in range(loads):
            print("%s load %d/%d" % (bit, k + 1, loads))
            one_load(bit, st)
        summary[bit] = st
    stop_clock()
    q, o = summary[VARIANTS[0]], summary[VARIANTS[1]]
    still = sum(q[k][p] for k in ("start", "clock", "pulse", "square") for p in od.PROBES) == 0
    inj = all(q["inject"][p] == q["injects"] for p in od.PROBES)
    print("RESULT control %s: %s (edges with the clock stopped: %s; inject exact: %s)" % (
        VARIANTS[0], "PASS" if still and inj else "FAIL", "none" if still else "SOME", tally(q, "inject", q["injects"])))
    for bit, s in summary.items():
        print("RESULT %s: free-running after config %s loads; self-sustaining after the kick: clock %s, pulse %s, "
              "square %s kicks; inject exact %s, at %s MHz (info) %s" % (
                  bit, tally(s, "start", loads), tally(s, "clock", s["kicks"]), tally(s, "pulse", s["kicks"]),
                  tally(s, "square", s["kicks"]), tally(s, "inject", s["injects"]),
                  "/".join("%g" % (hz / MHZ) for hz in INJECT_INFO_HZ), tally(s, "inject_info", loads * len(INJECT_INFO_HZ))))
    return summary
