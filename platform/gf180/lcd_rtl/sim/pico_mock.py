#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""pico_mock.py: run pico/lcd_rtl.py (with platform/gf180/pico/gf180_board.py) on the host against fake machine modules
and a fake fabric that sends lcd_rtl_seq's reports (CRCs from lcd_rtl_crc.py, timing from the clk counts): reset held
low during the load, UART baud = clock / 16, PASS on good reports, FAIL on a wrong CRC, a missing report or junk."""
import os
import sys
import tempfile
import time
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "pico"), str(HERE.parent / "pico")]
RST_N, UART_RX = 10, 9
CONFIG_SPI = 0
BITSTREAM = bytes(range(64))
MS = 1000


class Clock:
    ms = 0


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
            return 0                              # fpga_busy low
        if self.n == RST_N and v and not Pin.state.get(RST_N):
            fabric.release()
        if self.n == RST_N and not v:
            fabric.hold()
        Pin.state[self.n] = v


class SPI:
    MSB = 0

    def __init__(self, i, **k):
        self.i = i

    def write(self, d):
        assert self.i == CONFIG_SPI
        assert Pin.state.get(RST_N) == 0 and Pin.mode.get(RST_N) == Pin.OUT, "design reset not held during the load"
        assert d == BITSTREAM
        fabric.configured = True


class PWM:
    last = 0

    def __init__(self, pin, freq, duty_u16):
        PWM.last = freq

    def freq(self):
        return PWM.last


class UART:
    def __init__(self, i, baudrate, tx, rx, rxbuf):
        assert rx.n == UART_RX
        assert baudrate == PWM.last // t.BAUD_DIV, "baud != clock / 16"
        fabric.uart = self

    def any(self):
        return len(fabric.ready())

    def read(self):
        d = fabric.ready()
        fabric.sent += len(d)
        return d or None


class Fabric:
    """reports at the times the design sends them; `bad` = report index with a wrong CRC, `stop` = reports sent."""

    def __init__(self, bad=None, stop=None, junk=False):
        self.bad, self.stop, self.junk = bad, stop, junk
        self.configured, self.t_rel, self.stream, self.sent, self.uart = False, None, [], 0, None

    def hold(self):
        self.t_rel, self.stream, self.sent = None, [], 0

    def release(self):
        assert self.configured, "reset released before the load"
        f = PWM.last
        self.t_rel = Clock.ms
        self.stream = []
        n_rep = 1 + 2 * t.FRAMES + 2
        if self.stop is not None:
            n_rep = self.stop
        for n in range(n_rep):
            clks = t.START_CLKS + n * t.FRAME_CLKS
            at = self.t_rel + clks * MS // f
            if n == 0:
                rep = [t.MAGIC, 0, tab.CRC_START]
            else:
                fr = (n - 1) % t.FRAME_MOD
                rep = [t.MAGIC | t.KIND_FRAME, fr, tab.CRC_FRAME[fr]]
            if n == self.bad:
                rep[2] ^= 1
            data = bytes((rep[0], rep[1], rep[2] & 0xFF, rep[2] >> 8, t.TRAIL))
            if self.junk and n == 1:
                data = b"\x00" + data
            self.stream.append((at, data))

    def ready(self):
        d = b"".join(data for at, data in self.stream if at <= Clock.ms)
        return d[self.sent:]


def sleep_ms(ms):
    Clock.ms += ms


m = types.ModuleType("machine")
m.Pin, m.SPI, m.PWM, m.UART = Pin, SPI, PWM, UART
sys.modules["machine"] = m
time.sleep_ms = sleep_ms
time.ticks_ms = lambda: Clock.ms
time.ticks_diff = lambda a, b: a - b
sys.dont_write_bytecode = True
import lcd_rtl as t  # noqa: E402
import lcd_rtl_crc as tab  # noqa: E402

tmp = tempfile.TemporaryDirectory()
os.chdir(tmp.name)
Path(t.BITSTREAM).write_bytes(BITSTREAM)


def case(name, want_ok, call, **kw):
    global fabric
    fabric = Fabric(**kw)
    Pin.state.clear()
    Pin.mode.clear()
    ok = call()
    assert ok == want_ok, (name, ok)
    print("case %-10s %s" % (name, "PASS" if want_ok else "FAIL as expected"))


case("good", True, t.run)
case("good 8.9M", True, lambda: t.run(div=14))
case("bad crc", False, t.run, bad=2)
case("bad start", False, t.run, bad=0)
case("silent", False, t.run, stop=0)
case("short", False, t.run, stop=2)
case("junk", False, t.run, junk=True)
fabric = Fabric()
res = t.sweep()
assert [ok for _, ok in res] == [True] * len(t.SWEEP_DIVS) and PWM.last == t.SYS_CLK // t.DIV_DOOM
print("sweep: %d clocks PASS, ends at Doom's clock" % len(res))
print("MOCK PASS")
