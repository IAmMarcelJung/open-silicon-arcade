#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""pico_mock.py <uart.hex> <bitstream name>: run pico/rf_run.py on the host with fake machine / gf180_board modules; the
fake UART replays the sim UART stream in chunks. Exercises the runner + decoder without a board."""
import sys
import time
import types
from pathlib import Path

CHUNK = 37                              # bytes per UART read (arbitrary, not frame aligned)
SYS_CLK = 125_000_000
hexfile, bitname = sys.argv[1:3]
stream = bytes(int(x, 16) for x in Path(hexfile).read_text().split())

m = types.ModuleType("machine")


class Pin:
    IN, OUT = 0, 1

    def __init__(self, n, mode=IN, value=None):
        self.n, self.v = n, value or 0

    def value(self, v=None):
        if v is None:
            return 0                     # fpga_busy low = config done
        self.v = v


class PWM:
    def __init__(self, pin, freq, duty_u16):
        self.f = SYS_CLK // round(SYS_CLK / freq)

    def freq(self):
        return self.f


class UART:
    def __init__(self, uid, baudrate, tx, rx, rxbuf):
        self.pos = 0

    def any(self):
        return 0

    def read(self):
        if self.pos >= len(stream):
            return None
        d = stream[self.pos:self.pos + CHUNK]
        self.pos += CHUNK
        return d


m.Pin, m.PWM, m.UART = Pin, PWM, UART
sys.modules["machine"] = m
b = types.ModuleType("gf180_board")
b.load = lambda name, hold: print("mock load", name, hold)
sys.modules["gf180_board"] = b
time.ticks_ms = lambda: int(time.monotonic() * 1000)
time.ticks_diff = lambda a, b: a - b
time.sleep_ms = lambda ms: time.sleep(ms / 1000)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pico"))
import rf_run  # noqa: E402

rf_run.run(bitname, freqs=(10_000_000,), wins=3)
