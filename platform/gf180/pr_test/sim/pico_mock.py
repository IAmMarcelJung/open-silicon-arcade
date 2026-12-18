#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""pico_mock.py <package dir with pr_a.bit pr_b.bit pr_*.bin> [FAULT]: run pico/pr_run.py on the host with fake
machine / gf180_board modules and virtual time. The fake chip applies the real packet files (column frames equal to
pr_b.bit's -> those LUT bits show B) and streams the frames pr_test would send; pads are silent during a load and
while the chip is in reset until the next desync. FAULT (runner must report FAIL): restart (design restarts at a load),
flip (a keeper bit flips at a load), ignore (packets not seen), noapply (frames not written)."""
import struct
import sys
import time
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "pico"))
sys.path.insert(0, str(HERE.parent / "tools"))
import pr_decode as pd  # noqa: E402
import bit_partial as bp  # noqa: E402

SYS_CLK = 125_000_000
BAUD_DIV = 16
UART_BITS = 10
READ_COST_MS = 0.2          # virtual time per UART read call
FLIP_BIT = 1 << 20
JEDEC = "ef4016"
PIN_RST = 10
CLK_PER_SCK = 10           # = gf180_board.CLK_PER_SCK
pkdir = Path(sys.argv[1])
fault = sys.argv[2] if len(sys.argv) > 2 else ""
FRAMES_B = bp.frames_of_bit(bp.words(pkdir / "pr_b.bit"))
FRAMES_A = bp.frames_of_bit(bp.words(pkdir / "pr_a.bit"))


class Chip:
    def __init__(self):
        self.vt = 0.0               # ms
        self.f = 0
        self.start = None           # design start (ms)
        self.next = 0               # next frame index to emit
        self.silent = []            # [t0, t1) pads high-Z
        self.hiz_from = None        # chip reset: high-Z until the next desync
        self.events = []            # (t, mask, nload, bcnt, seq_base, cyc_xor) from t on
        self.mask = self.nload = self.bcnt = self.seq_base = self.cyc_xor = 0

    def frame_ms(self):
        return (1 << pd.FRAME_LOG2) * 1000 / self.f

    def state_at(self, t):
        st = (0, 0, 0, 0, 0)
        for e in self.events:
            if e[0] <= t:
                st = e[1:]
        return st

    def read(self):
        self.vt += READ_COST_MS
        if self.start is None:
            return None
        out = b""
        tx_ms = pd.N_FRAME * UART_BITS * BAUD_DIV * 1000 / self.f
        while True:
            t = self.start + self.next * self.frame_ms()
            if t + tx_ms > self.vt:
                break
            n = self.next
            self.next += 1
            hiz = [(a, b) for a, b in self.silent] + ([(self.hiz_from, 1e18)] if self.hiz_from is not None else [])
            if any(a < t + tx_ms and t < b for a, b in hiz):
                continue
            mask, nload, bcnt, base, cx = self.state_at(t)
            seq = (n - base) & pd.SEQ_MASK
            s = seq % pd.NSEL
            tab = (pd.TAB["A"][s] & ~mask | pd.TAB["B"][s] & mask) & pd.ALL_LUTS
            fr = bytearray(pd.encode(seq, tab, bcnt, nload))
            cyc = struct.unpack("<I", fr[4:8])[0] ^ cx
            fr[4:8] = struct.pack("<I", cyc)
            out += fr
        return out or None

    def load_partial(self, data, baud):
        w = list(struct.unpack(">%dI" % (len(data) // 4), data))
        busy_ms = (len(w) - bp.HDR_WORDS) * 32 * 1000 / baud
        t0 = self.vt + len(w[:bp.HDR_WORDS]) * 32 * 1000 / baud
        self.vt = t0 + busy_ms
        if self.hiz_from is not None:       # chip reset: pads high-Z until this desync
            self.silent.append((self.hiz_from, t0))
            self.hiz_from = None
        self.silent.append((t0, self.vt))
        if fault == "ignore":
            return
        st, _ = bp.emulate(w)
        if fault != "noapply":
            for c, bits in pd.COL_LUTS.items():
                cf = {k: v for k, v in st.items() if k[0] == c}
                if cf and all(FRAMES_B[k] == v for k, v in cf.items()):
                    self.mask |= bits
                elif cf and all(FRAMES_A[k] == v for k, v in cf.items()):
                    self.mask &= ~bits
        self.nload += 1
        self.bcnt += round(busy_ms * self.f / 1000)
        n_now = int((self.vt - self.start) / self.frame_ms()) + 1
        if fault == "restart":
            self.seq_base = n_now
        if fault == "flip":
            self.cyc_xor = FLIP_BIT
        self.events.append((self.vt, self.mask, self.nload, self.bcnt, self.seq_base, self.cyc_xor))


chip = Chip()
m = types.ModuleType("machine")


class Pin:
    IN, OUT, PULL_UP = 0, 1, 2

    def __init__(self, n, mode=IN, pull=None, value=None):
        self.n = n
        if value is not None:
            self.value(value)

    def value(self, v=None):
        if v is None:
            return 0
        if self.n == PIN_RST and v and chip.start is None:
            chip.start = chip.vt


class UART:
    def __init__(self, uid, baudrate, tx, rx, rxbuf):
        pass

    def any(self):
        return 0

    def read(self):
        return chip.read()


m.Pin, m.UART = Pin, UART
sys.modules["machine"] = m
b = types.ModuleType("gf180_board")


def set_clock(f):
    chip.f = SYS_CLK // round(SYS_CLK / f)
    return chip.f


def jedec():
    chip.hiz_from = chip.vt
    return JEDEC


b.load = lambda path, hold: print("mock load", path, hold)
b.set_clock = set_clock
b.load_partial = lambda data, clk: chip.load_partial(data, clk // CLK_PER_SCK) or clk // CLK_PER_SCK
b.jedec = jedec
b.release = lambda: None
sys.modules["gf180_board"] = b


def advance(ms):
    chip.vt += ms


time.ticks_ms = lambda: int(chip.vt)
time.ticks_diff = lambda a, b: a - b
time.sleep_ms = advance
import pr_run  # noqa: E402

pr_run.DIR = str(pkdir) + "/"
ok = pr_run.run()
sys.exit(0 if ok == (not fault) else 1)
