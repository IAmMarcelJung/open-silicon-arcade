#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""pico_mock.py: run pico/bounce.py (with platform/gf180/pico/gf180_board.py) on the host against fake machine / rp2
modules at register level: DMA channels (CTRL_TRIG / AL1_CTRL, chaining, TRANS_COUNT reload, address increments), the
CRC sniffer (word fed MSB first; the runner's self-test must find BSWAP) and a fake fabric whose PIO words are the
model's real stream (bounce_model.py) at the design's clk timing. PASS on good streams; the right FAIL line for a wrong
body / tail, no init, a stop, a PIO overrun; sweep and fine steps restore the clocks."""
import bisect
import os
import sys
import tempfile
import time
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "pico"), str(HERE.parent / "pico")]
import bounce_model as model  # noqa: E402

SW0, TRST = 8, 13
BITSTREAM = bytes(range(64))
WORD = 4
MASK32 = 0xFFFF_FFFF
RAM_BASE = 0x2000_0000
ALIGN = 16
SYS_DEFAULT = 125_000_000
ACCESS_US = 1                     # one mem32 access from MicroPython
FORCE_WORDS_PER_US = 10           # unpaced DMA (conservative)
FORCE_BUDGET_MAX = 1e6
PIO_FIFO_DEPTH = 8                # RX joined
STARVE_WORDS = 20
DMA_CHANNELS = 12
CTRL_RW = 0x00FF_FFFF             # CTRL bits 23..0 (BUSY and the error flags are status)
ERR_LSB, ERR_MASK = 29, 0x3       # WRITE_ERROR 29, READ_ERROR 30
WRITE_ERROR, READ_ERROR, AHB_ERROR = 29, 30, 31
FLEVEL_RX0, FLEVEL_STRIDE = 4, 8
PIO_TEST_CYCLES = 33              # bounce.ones: mov + push [31]
TEST_WORD = b"\xff" * WORD
INF = float("inf")


class Clock:
    us = 0


class Mem:
    """fake address space: RAM buffers (addressof) + DMA / PIO registers."""
    bufs = []                                     # (base, buffer)
    top = RAM_BASE
    regs = {}

    @classmethod
    def addressof(cls, buf):
        for base, b in cls.bufs:
            if b is buf:
                return base
        base = cls.top
        cls.top += (len(buf) + ALIGN) // ALIGN * ALIGN + ALIGN
        cls.bufs.append((base, buf))
        return base

    @classmethod
    def ram(cls, a):
        for base, b in cls.bufs:
            if base <= a < base + len(b):
                return b, a - base
        return None


class Mem32:
    """MicroPython mem32: every access takes ACCESS_US; reads come back signed."""

    def __getitem__(self, a):
        Clock.us += ACCESS_US
        hw.pump(Clock.us)
        v = hw.read_reg(a)
        return v - (1 << 32) if v >> 31 else v

    def __setitem__(self, a, v):
        Clock.us += ACCESS_US
        hw.pump(Clock.us)
        hw.write_reg(a, v & MASK32)


class Channel:
    def __init__(self, c):
        self.c = c
        self.read = self.write = self.reload = self.count = self.ctrl = self.err = 0
        self.busy = False


class Hardware:
    """RP2040 DMA (channels, aliases, chaining, rings, abort, bus errors) + CRC sniffer + PIO0 SM0 RX FIFO (8 words,
    kept between runs: only StateMachine() clears it) fed by the fake fabric word by word at the design's timing.
    Unpaced DMA moves FORCE_WORDS_PER_US; a channel paced by the PIO DREQ takes each word when it is in the FIFO."""

    def __init__(self, b):
        self.b = b
        self.ch = {}
        self.sniff_ctrl = self.sniff = self.fdebug = self.abort_pending = 0
        self.fifo = []                            # SM0 (capture) RX FIFO: words
        self.sm_on = False
        self.fifo1, self.sm1_on, self.t1, self.period1 = [], False, INF, 0.0   # SM1: the paced chain test
        self.idx = 0                              # fabric words sent since sw0 release
        self.now = 0
        self.budget = 0.0
        self.faults = []                          # misuse a board would punish (retrigger busy, zero count)

    # registers (CPU and DMA as bus master)
    def _chan(self, a):
        b = self.b
        if b.DMA_BASE <= a < b.DMA_BASE + DMA_CHANNELS * b.CH_STRIDE:
            c, off = divmod(a - b.DMA_BASE, b.CH_STRIDE)
            assert c in self.ch, "channel %d not claimed" % c
            return self.ch[c], off
        return None, None

    def is_reg(self, a):
        b = self.b
        return self._chan(a)[0] is not None or a in (b.SNIFF_CTRL, b.SNIFF_DATA, b.CHAN_ABORT, b.PIO_FDEBUG,
                                                      b.PIO_FLEVEL, b.PIO_SM0_ADDR)

    def read_reg(self, a):
        b = self.b
        ch, off = self._chan(a)
        if ch is not None:
            if off == b.READ_ADDR:
                return ch.read
            if off == b.WRITE_ADDR:
                return ch.write
            if off == b.TRANS_COUNT:
                return ch.count
            if off in (b.CTRL_TRIG, b.AL1_CTRL):
                err = ch.err << ERR_LSB | (bool(ch.err) << AHB_ERROR)
                return ch.ctrl | ch.busy << b.CTRL_BUSY | err
            raise AssertionError("read of DMA alias %#x" % off)
        if a == b.SNIFF_CTRL:
            return self.sniff_ctrl
        if a == b.SNIFF_DATA:
            return self.sniff
        if a == b.CHAN_ABORT:
            v, self.abort_pending = self.abort_pending, 0     # flushes after one poll
            return v
        if a == b.PIO_FDEBUG:
            return self.fdebug
        if a == b.PIO_FLEVEL:
            return len(self.fifo) << FLEVEL_RX0 | len(self.fifo1) << (FLEVEL_RX0 + FLEVEL_STRIDE)
        if a == b.PIO_SM0_ADDR:
            return 0
        raise AssertionError("read of %08x" % a)

    def write_reg(self, a, v):
        b = self.b
        ch, off = self._chan(a)
        if ch is not None:
            if off == b.READ_ADDR:
                ch.read = v
            elif off == b.WRITE_ADDR:
                ch.write = v
            elif off == b.TRANS_COUNT:
                ch.reload = v
            elif off in (b.CTRL_TRIG, b.AL1_CTRL):
                ch.err &= ~(v >> ERR_LSB) & ERR_MASK          # READ/WRITE_ERROR: write 1 to clear
                ch.ctrl = v & CTRL_RW
                if off == b.CTRL_TRIG:
                    self.trigger(ch.c)
            elif off == b.AL1_TRANS_COUNT_TRIG:
                ch.reload = v
                self.trigger(ch.c)
            else:
                raise AssertionError("write of DMA alias %#x" % off)
        elif a == b.SNIFF_CTRL:
            self.sniff_ctrl = v
        elif a == b.SNIFF_DATA:
            self.sniff = v
        elif a == b.CHAN_ABORT:
            for c, x in self.ch.items():
                if v >> c & 1:
                    x.busy = False
            self.abort_pending = v
        elif a == b.PIO_FDEBUG:
            self.fdebug &= ~v
        else:
            raise AssertionError("write of %08x" % a)

    def trigger(self, c):
        ch = self.ch[c]
        if not ch.ctrl >> self.b.CTRL_EN & 1:
            return
        if ch.busy:
            self.faults.append("trigger of busy channel %d" % c)
            return
        if not ch.reload:
            self.faults.append("trigger of channel %d with count 0" % c)
            return
        ch.busy, ch.count = True, ch.reload
        self.drain()

    # bus
    def _bus_read(self, a):
        if self.is_reg(a):
            return self.read_reg(a)
        r = Mem.ram(a)
        return None if r is None else int.from_bytes(r[0][r[1]:r[1] + WORD], "little")

    def _bus_write(self, a, v):
        if self.is_reg(a):
            self.write_reg(a, v)
            return True
        r = Mem.ram(a)
        if r is None:
            return False
        r[0][r[1]:r[1] + WORD] = v.to_bytes(WORD, "little")
        return True

    def _next(self, addr, ctrl, incr_bit, sel):
        b = self.b
        if not ctrl >> incr_bit & 1:
            return addr
        ring = ctrl >> b.CTRL_RING_SIZE & 0xF
        nxt = addr + WORD
        if ring and (ctrl >> b.CTRL_RING_SEL & 1) == sel:
            mask = (1 << ring) - 1
            nxt = addr & ~mask | nxt & mask
        return nxt & MASK32

    def _sniffed(self, c, ctrl, data):
        """sniffer: CRC-32 engine fed each word MSB first (BSWAP: bytes swapped first); other modes: not MPEG-2."""
        b = self.b
        sc = self.sniff_ctrl
        if not (ctrl >> b.CTRL_SNIFF & 1 and sc >> b.SNIFF_EN & 1 and sc >> b.SNIFF_DMACH & 0xF == c):
            return
        calc, bswap, rev = sc >> b.SNIFF_CALC & 0xF, sc >> b.SNIFF_BSWAP & 1, sc >> b.SNIFF_OUT_REV & 1
        if not bswap:
            data = b"".join(data[i:i + WORD][::-1] for i in range(0, len(data), WORD))
        self.sniff = model.crc32_mpeg2(data, self.sniff)
        if calc or rev:
            self.sniff ^= 0x5A5A_5A5A                # any other mode: a different value

    def _complete(self, ch):
        ch.busy = False
        chain = ch.ctrl >> self.b.CTRL_CHAIN & 0xF
        if chain != ch.c:
            self.trigger(chain)

    def _step(self, ch):
        """one unpaced transfer."""
        b = self.b
        v = self._bus_read(ch.read)
        if v is None:
            ch.err |= 1 << (READ_ERROR - ERR_LSB)
            ch.busy = False
            return
        if not self._bus_write(ch.write, v):
            ch.err |= 1 << (WRITE_ERROR - ERR_LSB)
            ch.busy = False
            return
        self._sniffed(ch.c, ch.ctrl, v.to_bytes(WORD, "little"))
        ch.read = self._next(ch.read, ch.ctrl, b.CTRL_INCR_READ, b.RING_READ)
        ch.write = self._next(ch.write, ch.ctrl, b.CTRL_INCR_WRITE, b.RING_WRITE)
        ch.count -= 1
        if not ch.count:
            self._complete(ch)

    def _dreq_channel(self, sm=0):
        b = self.b
        chs = [x for x in self.ch.values() if x.busy and x.ctrl >> b.CTRL_EN & 1 and
               x.ctrl >> b.CTRL_TREQ & 0x3F == b.DREQ_PIO0_RX0 + sm]
        assert len(chs) <= 1, "two channels on the PIO DREQ"
        if chs:
            assert chs[0].read == b.PIO_RXF0 + sm * WORD and not chs[0].ctrl >> b.CTRL_INCR_READ & 1
            assert not chs[0].ctrl >> b.CTRL_INCR_WRITE & 1
        return chs[0] if chs else None

    def _starving(self):
        o = fabric.overrun_at
        return o is not None and o <= self.idx < o + STARVE_WORDS

    def _take(self, ch, data):
        """the DREQ channel moves `data` (whole words) from the RX FIFO."""
        if not self._bus_write(ch.write, int.from_bytes(data[-WORD:], "little")):
            ch.err |= 1 << (WRITE_ERROR - ERR_LSB)
            ch.busy = False
            return
        self._sniffed(ch.c, ch.ctrl, bytes(data))
        ch.count -= len(data) // WORD
        if not ch.count:
            self._complete(ch)

    def drain(self):
        ch = self._dreq_channel()
        if ch and self.fifo and not self._starving():
            k = min(len(self.fifo), ch.count)
            data = b"".join(self.fifo[:k])
            del self.fifo[:k]
            self._take(ch, data)
        ch = self._dreq_channel(1)
        if ch and self.fifo1:
            k = min(len(self.fifo1), ch.count)
            data = b"".join(self.fifo1[:k])
            del self.fifo1[:k]
            self._take(ch, data)
            if self.sm1_on:
                self.t1 = max(self.t1, self.now)          # a blocked push goes on

    def _force(self, until):
        """unpaced channels run until `until` (us)."""
        if until <= self.now:
            return
        self.budget = min(self.budget + (until - self.now) * FORCE_WORDS_PER_US, FORCE_BUDGET_MAX)
        self.now = until
        while self.budget >= 1:
            chs = [x for x in self.ch.values() if x.busy and x.ctrl >> self.b.CTRL_EN & 1 and
                   x.ctrl >> self.b.CTRL_TREQ & 0x3F == self.b.TREQ_FORCE]
            if not chs:
                break
            for x in chs:
                if x.busy and self.budget >= 1:
                    self._step(x)
                    self.budget -= 1

    def pump(self, to):
        """hardware runs up to time `to` (us)."""
        while True:
            live = fabric.t_rel is not None and self.idx < fabric.nwords
            nxt = fabric.us_of(self.idx) if live else INF
            nxt1 = self.t1 if self.sm1_on and len(self.fifo1) < PIO_FIFO_DEPTH else INF
            if nxt1 <= min(to, nxt):
                self._force(nxt1)
                self.fifo1.append(TEST_WORD)
                self.t1 = nxt1 + self.period1
                if len(self.fifo1) == PIO_FIFO_DEPTH:
                    self.fdebug |= 1 << (self.b.FDEBUG_RXSTALL + 1)    # push(block) stalls: no word lost
                self.drain()
                continue
            self._force(min(to, nxt))
            if nxt > to:
                break
            if not self.sm_on:                    # SM off: steps go by uncaptured
                self.idx = max(self.idx + 1, fabric.words_by(to))
                continue
            ch = self._dreq_channel()
            if ch and not self.fifo and not self._starving():
                k = min(ch.count, fabric.words_by(to) - self.idx)
                if fabric.overrun_at is not None and self.idx < fabric.overrun_at:
                    k = min(k, fabric.overrun_at - self.idx)
                k = max(k, 1)
                data = fabric.data[self.idx * WORD:(self.idx + k) * WORD]
                self.idx += k
                self._force(fabric.us_of(self.idx - 1))
                self._take(ch, data)
                continue
            word = fabric.data[self.idx * WORD:(self.idx + 1) * WORD]
            self.idx += 1
            if len(self.fifo) < PIO_FIFO_DEPTH:
                self.fifo.append(word)
            else:
                self.fdebug |= 1 << (self.b.FDEBUG_RXSTALL + self.b.SM)    # SM stalled: this step is lost
            self.drain()


class Fabric:
    """SPI stream of the configured design after sw0 rises; words of a segment come evenly spread over its clks.
    bad = ("body"|"tail", frame) flips one bit; stop = segments sent; silent = nothing; overrun_at = word index from
    which the capture DMA is starved for STARVE_WORDS words (the PIO FIFO overflows)."""

    def __init__(self, frames=40, bad=None, stop=None, silent=False, overrun_at=None):
        self.configured = False
        self.t_rel = None
        segs = [model.words(model.init_steps())]
        for k, (body, tail) in enumerate(model.frames(frames)):
            for kind, d in (("body", body), ("tail", tail)):
                if bad == (kind, k):
                    d = bytearray(d)
                    d[len(d) // 2] ^= 1
                segs.append(bytes(d))
        if stop is not None:
            segs = segs[:stop]
        if silent:
            segs = []
        self.data = b"".join(segs)
        self.nwords = len(self.data) // WORD
        self.segs, t, w = [], 0, 0                # (start clk, end clk, first word, words)
        for i, s in enumerate(segs):
            end = model.SEG_INIT_CLKS if i == 0 else t + (model.BODY_CLKS if i % 2 else model.TAIL_CLKS)
            self.segs.append((t, end, w, len(s) // WORD))
            t, w = end, w + len(s) // WORD
        self.firsts = [x[2] for x in self.segs]
        self.overrun_at = overrun_at

    def release(self):
        assert self.configured, "sw0 released before the load"
        self.t_rel = Clock.us
        self.f = PWM.last
        hw.idx = 0

    def hold(self):
        self.t_rel = None

    def us_of(self, i):
        """time word i is complete in the PIO (us)."""
        s, e, w, n = self.segs[bisect.bisect_right(self.firsts, i) - 1]
        return self.t_rel + (s + (i - w + 1) * (e - s) / n) * 1e6 / self.f

    def words_by(self, us):
        if self.t_rel is None or not self.segs:
            return 0
        clks = (us - self.t_rel) * self.f / 1e6
        done = 0
        for s, e, w, n in self.segs:
            if clks >= e:
                done = w + n
            else:
                if clks > s:
                    done = w + int((clks - s) * n / (e - s))
                break
        return done


class Pin:
    IN, OUT = 0, 1
    state, mode = {}, {}

    def __init__(self, n, mode=None, value=None):
        self.n = n
        if mode is not None:
            Pin.mode[n] = mode
        if value is not None:
            self.value(value)

    def value(self, v=None):
        if v is None:
            if self.n == TRST:
                return 1 if fabric.words_by(Clock.us) else 0
            return 0                              # fpga_busy low
        if self.n == SW0 and v and not Pin.state.get(SW0):
            fabric.release()
        if self.n == SW0 and not v:
            fabric.hold()
        Pin.state[self.n] = v


class SPI:
    MSB = 0

    def __init__(self, i, **k):
        pass

    def write(self, d):
        assert Pin.state.get(SW0) == 0 and Pin.mode.get(SW0) == Pin.OUT, "sw0 not held low during the load"
        assert d == BITSTREAM
        fabric.configured = True


class PWM:
    last = 0

    def __init__(self, pin, freq, duty_u16):
        PWM.last = freq

    def freq(self):
        return PWM.last


class Machine:
    sys_hz = SYS_DEFAULT
    reachable = None

    @staticmethod
    def freq(hz=None):
        if hz is None:
            return Machine.sys_hz
        if hz != SYS_DEFAULT and hz not in Machine.reachable:
            raise ValueError("cannot set")
        Machine.sys_hz = hz


class StateMachine:
    """rp2.StateMachine: init = pio_sm_init (SM off, FIFOs and the stall flag cleared). SM0 = capture, SM1 = the
    paced chain test (all-ones words, one per PIO_TEST_CYCLES)."""

    def __init__(self, i, prog, freq, in_base=None, jmp_pin=None):
        self.i = i
        hw.fdebug &= ~(1 << (t.FDEBUG_RXSTALL + i))
        if i == t.SM:
            assert prog is t.spi_cap and freq == Machine.sys_hz and in_base.n == t.PIN_MOSI and jmp_pin.n == t.PIN_CS
            hw.sm_on = False
            hw.fifo.clear()
        else:
            assert i == t.TEST_SM == 1 and prog is t.ones
            hw.sm1_on = False
            hw.fifo1.clear()
            hw.period1 = PIO_TEST_CYCLES * 1e6 / freq

    def active(self, on):
        hw.pump(Clock.us)
        if self.i == t.SM:
            hw.sm_on = bool(on)
        else:
            hw.sm1_on = bool(on)
            hw.t1 = Clock.us + hw.period1 if on else INF

    def rx_fifo(self):
        return len(hw.fifo if self.i == t.SM else hw.fifo1)

    def get(self):
        return int.from_bytes((hw.fifo if self.i == t.SM else hw.fifo1).pop(0), "little")


class DMA:
    next_ch = 0

    def __init__(self):
        self.channel = DMA.next_ch
        DMA.next_ch += 1
        hw.ch[self.channel] = Channel(self.channel)

    def close(self):
        ch = hw.ch[self.channel]
        ch.ctrl, ch.busy = 0, False


def asm_pio(**kw):
    return lambda fn: fn


def sleep_ms(ms):
    Clock.us += ms * 1000
    hw.pump(Clock.us)


def ticks_ms():
    return Clock.us // 1000


m = types.ModuleType("machine")
m.Pin, m.SPI, m.PWM, m.mem32, m.freq = Pin, SPI, PWM, Mem32(), Machine.freq
sys.modules["machine"] = m
r = types.ModuleType("rp2")
r.asm_pio, r.StateMachine, r.DMA = asm_pio, StateMachine, DMA
r.PIO = types.SimpleNamespace(SHIFT_LEFT=0, JOIN_RX=2)
sys.modules["rp2"] = r
u = types.ModuleType("uctypes")
u.addressof = Mem.addressof
sys.modules["uctypes"] = u
time.sleep_ms = sleep_ms
time.ticks_ms = ticks_ms
time.ticks_diff = lambda a, b: a - b
sys.dont_write_bytecode = True
import bounce as t  # noqa: E402

Machine.reachable = set(t.sys_clocks())
assert t.crc32_mpeg2(b"123456789") == model.crc32_mpeg2(b"123456789") == 0x0376E6E7
tmp = tempfile.TemporaryDirectory()
os.chdir(tmp.name)
for name in (t.BITSTREAM, "bounce_loops.bit"):
    Path(name).write_bytes(BITSTREAM)
hw = None
fabric = None
fails = 0


def setup(stale=False, **kw):
    """stale: the PIO RX FIFO still holds 8 words of an earlier run (full, stall flag set): as on the board."""
    global hw, fabric
    DMA.next_ch = 2                               # channels 0/1 taken by others
    Mem.bufs, Mem.top = [], RAM_BASE
    Clock.us = 0
    hw = Hardware(t)
    fabric = Fabric(**kw)
    if stale:
        hw.fifo = [bytes((0xA5, i, 0x5A, i)) for i in range(PIO_FIFO_DEPTH)]
        hw.fdebug |= 1 << (t.FDEBUG_RXSTALL + t.SM)
    Pin.state.clear()
    Pin.mode.clear()
    Machine.sys_hz = SYS_DEFAULT


def case(name, want, call, expect=None, **kw):
    """want: True / False / None (self-test fail); expect: text that must appear in the output."""
    global fails
    import io
    import contextlib
    setup(**kw)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        res = call()
    txt = out.getvalue()
    hw.pump(Clock.us)
    good = (res == want and (expect is None or expect in txt) and Machine.sys_hz == SYS_DEFAULT and
            not hw.faults and not any(x.busy for x in hw.ch.values()))
    if hw.faults:
        txt += "DMA misuse: %s\n" % "; ".join(hw.faults[:4])
    fails += not good
    print("case %-12s %s" % (name, "PASS" if good else "BAD (returned %r)\n%s" % (res, txt)))
    return txt


txt = case("good 5.0M", True, t.run)
print("    " + "\n    ".join(txt.strip().splitlines()[-3:]))
case("good 12.5M", True, lambda: t.run(div=10, frames=4))
case("stale fifo", True, lambda: t.run(frames=3), "init: CRC f15a3d31 OK", stale=True)
case("loops bit", True, lambda: t.run(bitstream="bounce_loops.bit", frames=2))
case("bad body", False, lambda: t.run(frames=4), "WRONG CRC: 1 body", bad=("body", 2))
case("bad tail", False, lambda: t.run(frames=4), "WRONG CRC: 1 tail", bad=("tail", 1))
case("silent", False, lambda: t.run(frames=2), "NO FRAMES: no init", silent=True)
case("stops", False, lambda: t.run(frames=4), "NO FRAMES: stopped", stop=4)
case("overrun", False, lambda: t.run(frames=2), "CAPTURE OVERRUN", overrun_at=1000)
res = []
txt = case("sweep", True, lambda: res.append(t.sweep()) or all(ok for _, ok in res[0]))
assert len(res[0]) == len(t.SWEEP_DIVS) and PWM.last == t.SYS_CLK // t.DIV_UPSTREAM, (res, PWM.last)
res = []
txt = case("fine", True, lambda: res.append(t.fine((9.0, 9.27, 10.1))) or all(ok for _, ok in res[0]), "back at sys 125")
for f, ok in res[0]:
    print("    fine step %.4f MHz" % (f / 1e6))
assert all(abs(f - w * 1e6) / (w * 1e6) < 0.01 for (f, _), w in zip(res[0], (9.0, 9.27, 10.1)))


def bad_sniffer():
    hw._sniffed = lambda c, ctrl, d: setattr(hw, "sniff", 0)
    return t.run(frames=1)


case("selftest", None, bad_sniffer, "SNIFFER SELF-TEST FAIL")


def no_rearm():
    """the TRANS_COUNT trigger alias only sets the count: A is never re-armed."""
    w = hw.write_reg

    def write_reg(a, v):
        ch, off = hw._chan(a)
        if ch is not None and off == t.AL1_TRANS_COUNT_TRIG:
            ch.reload = v
            return
        w(a, v)
    hw.write_reg = write_reg
    return t.run(frames=1)


def dreq_once():
    """as board run 1: a channel on a PIO DREQ ignores every trigger after its first sequence."""
    done = set()
    comp, trig = hw._complete, hw.trigger

    def complete(ch):
        if ch.ctrl >> t.CTRL_TREQ & 0x3F in (t.DREQ_PIO0_RX0 + t.SM, t.DREQ_PIO0_RX0 + t.TEST_SM):
            done.add(ch.c)
        comp(ch)

    def trigger(c):
        if c not in done:
            trig(c)
    hw._complete, hw.trigger = complete, trigger
    return t.run(frames=1)


def dreq_once_single():
    """the board run 1 fault (DREQ channel never re-armed): single mode needs no re-arm."""
    done = set()
    comp, trig = hw._complete, hw.trigger

    def complete(ch):
        if ch.ctrl >> t.CTRL_TREQ & 0x3F == t.DREQ_PIO0_RX0 + t.SM:
            done.add(ch.c)
        comp(ch)

    def trigger(c):
        if c not in done:
            trig(c)
    hw._complete, hw.trigger = complete, trigger
    return t.run(frames=4, single=True)


case("single 5.0M", True, lambda: t.run(frames=4, single=True), "init + 4 frames as one run: CRC")
case("single fault", True, dreq_once_single, "OK")
case("single body", False, lambda: t.run(frames=4, single=True), "WRONG CRC: 1 run", bad=("body", 3))
case("single tail", False, lambda: t.run(div=10, frames=2, single=True), "WRONG CRC: 1 run", bad=("tail", 1))
case("single starve", False, lambda: t.run(frames=2, single=True), "WRONG CRC: 1 run", overrun_at=30000)
res = []
case("single sweep", True, lambda: res.append(t.sweep(divs=(25, 16, 10), frames=2, single=True)) or
     all(ok for _, ok in res[0]))
case("no re-arm", None, no_rearm, "DMA CHAIN SELF-TEST FAIL (RAM)")
case("dreq once", None, dreq_once, "DMA CHAIN SELF-TEST FAIL (PIO paced)")
print("MOCK PASS" if not fails else "MOCK FAIL: %d cases" % fails)
sys.exit(1 if fails else 0)
