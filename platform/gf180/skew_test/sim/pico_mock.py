#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""pico_mock.py <predict.json> <out dir> [K S [FAULT]]: run pico/skew_run.py on the host (fake machine / gf180_board
modules, virtual time) against a fake chip, then tools/skew_read.py on the printed log, and check that the fit finds
the chip's k and s. Fake chip: tap fail period T = S * D - K * dclk (predict.json); per window a tap fails with
probability Phi((T - 1000 / f) / SIGMA); the control logic stops (no frames) above F_INFRA.
Frame seq 0 after each reset carries random stale bits (as on chip 1: the sticky flops have no reset); the runner
must drop it. FAULT: crc (every 7th frame corrupted: the runner must count CRC errors, the fit must still work)."""
import contextlib
import io
import json
import math
import random
import re
import subprocess
import sys
import tracemalloc
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "pico"))
import skew_decode as sd  # noqa: E402

SIGMA = 0.3                 # ns: threshold noise
F_INFRA = 13_000_000        # fake control logic limit
SEED = 1
LOAD_MS = 400
POLL_MS = 1
CRC_EVERY = 7
K_TOL, S_TOL = 0.06, 0.004
MS = 1000.0
NS = 1e9
PIN_RST, PIN_CLK = 10, 0
PWM_TOP = 0x40050000 + 0x10
DEFAULT_SYS = 125_000_000
HEAP_LIMIT = 64 * 1024      # peak bytes the runner may allocate (CPython objects; board: ~240 KB free, 16 KB blocks failed)


class Chip:
    def __init__(self, pred, k, s, fault):
        self.t_tap = {}
        for p in pred:
            self.t_tap[(p["col"], p["dir"], p["row"], p["psel"])] = s * p["D"] - k * p["dclk"]
        self.fault = fault
        self.ms = 0.0
        self.sys = DEFAULT_SYS
        self.top = 0
        self.run_from = None
        self.sent = 0
        self.rng = random.Random(SEED)
        self.nframe = 0

    def f(self):
        return self.sys / (self.top + 1)

    def frame(self, w):
        """bytes of window w (psel = w % 2) at the current clock"""
        ps = w % 2
        tclk = NS / self.f()
        bits = []
        for c, d, y in sd.sent_taps():
            z = (self.t_tap[(c, d, y, ps)] - tclk) / SIGMA
            p = 0.5 * math.erfc(-z / math.sqrt(2))    # P(fail) = Phi(z): fails when the clock is shorter
            bits.append(1 if self.rng.random() < p else 0)
        data = [((w & 0x7F) << 1) | ps]
        for b in range(sd.NB):
            data.append(sum(bits[8 * b + j] << j for j in range(8)))
        crc = 0
        for x in data:
            crc = sd.crc8_bits(crc, x)
        fr = bytes([sd.MAGIC] + data + [crc, sd.TRAIL])
        if w == 0:                                 # stale: the stickies keep bits from before the reset
            fr = self.stale_frame(data)
        self.nframe += 1
        if self.fault == "crc" and self.nframe % CRC_EVERY == 0:
            fr = fr[:3] + bytes([fr[3] ^ 1]) + fr[4:]
        return fr

    def stale_frame(self, data):
        data = [data[0]] + [x | (self.rng.getrandbits(8) & self.rng.getrandbits(8)) for x in data[1:]]
        crc = 0
        for x in data:
            crc = sd.crc8_bits(crc, x)
        return bytes([sd.MAGIC] + data + [crc, sd.TRAIL])

    def read(self):
        if self.run_from is None or self.f() > F_INFRA:
            return None
        per_ms = (sd.WIN_CLKS + sd.N_BYTES * sd.UART_BITS * sd.BAUD_DIV) / self.f() * MS
        done = int((self.ms - self.run_from) / per_ms)
        out = b"".join(self.frame(w) for w in range(self.sent, done))
        self.sent = done
        return out or None


def install(chip):
    t = types.ModuleType("time")
    t.sleep_ms = lambda n: setattr(chip, "ms", chip.ms + n)
    t.ticks_ms = lambda: int(chip.ms)
    t.ticks_diff = lambda a, b: a - b
    sys.modules["time"] = t

    m = types.ModuleType("machine")

    class Pin:
        OUT, IN = 1, 0

        def __init__(self, n, mode=None, value=None):
            self.n = n
            if value is not None:
                self.value(value)

        def value(self, v=None):
            if self.n == PIN_RST and v is not None:
                if v and chip.run_from is None:
                    chip.run_from, chip.sent = chip.ms, 0
                elif not v:
                    chip.run_from = None

    class PWM:
        def __init__(self, pin, freq=0, duty_u16=0):
            pass

    class UART:
        def __init__(self, *a, **kw):
            pass

        def any(self):
            return 0

        def read(self):
            chip.ms += POLL_MS
            return chip.read()

    class Mem:
        def __getitem__(self, a):
            return 0

        def __setitem__(self, a, v):
            if a == PWM_TOP:
                chip.top = v

    def freq(s=None):
        if s is None:
            return chip.sys
        chip.sys = s
    m.Pin, m.PWM, m.UART, m.mem32, m.freq = Pin, PWM, UART, Mem(), freq
    sys.modules["machine"] = m
    b = types.ModuleType("gf180_board")
    b.load = lambda path, hold=None, **kw: setattr(chip, "ms", chip.ms + LOAD_MS)
    sys.modules["gf180_board"] = b


def main():
    pred_path, out = Path(sys.argv[1]), Path(sys.argv[2])
    k = float(sys.argv[3]) if len(sys.argv) > 3 else 0.3
    s = float(sys.argv[4]) if len(sys.argv) > 4 else 1.0
    fault = sys.argv[5] if len(sys.argv) > 5 else ""
    out.mkdir(parents=True, exist_ok=True)
    chip = Chip(json.load(open(pred_path)), k, s, fault)
    install(chip)
    import skew_run  # noqa: E402
    skew_run.PLAN_FILE = str(HERE.parent / "pico" / skew_run.PLAN_FILE)
    buf = io.StringIO()
    tracemalloc.start()
    with contextlib.redirect_stdout(buf):
        skew_run.run("bitstreams/skew.bit")
    heap = tracemalloc.get_traced_memory()[1] - len(buf.getvalue().encode())
    tracemalloc.stop()
    tag = f"k{k}_s{s}{'_' + fault if fault else ''}"
    log = out / f"mock_{tag}.log"
    log.write_text(buf.getvalue())
    rd = subprocess.run([sys.executable, "-I", str(HERE.parent / "tools" / "skew_read.py"), str(log), str(pred_path)],
                        capture_output=True, text=True)
    (out / f"read_{tag}.txt").write_text(rd.stdout + rd.stderr)
    m = re.search(r"FIT .*s = ([\d.]+) .* k = (-?[\d.]+)", rd.stdout)
    ok = m is not None and abs(float(m.group(2)) - k) < K_TOL and abs(float(m.group(1)) - s) < S_TOL
    crc_seen = sum(int(x) for x in re.findall(r" crc (\d+) ", buf.getvalue()))
    if fault == "crc":
        ok &= crc_seen > 0
    nofr = "NO FRAMES" in buf.getvalue()
    ok &= nofr and heap <= HEAP_LIMIT
    print(f"mock {tag}: sweep {chip.ms / MS:.0f} s board time; runner peak heap {heap // 1024} KB "
          f"(limit {HEAP_LIMIT // 1024}); fit {m.group(0) if m else 'none'}; crc errors {crc_seen}; "
          f"no-frame steps above {F_INFRA / 1e6} MHz shown: {nofr} -> {'PASS' if ok else 'FAIL'}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
