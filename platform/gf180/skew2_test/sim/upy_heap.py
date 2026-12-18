# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# upy_heap.py <plan file> [variant] (unix MicroPython, run from pico/ with -X heapsize=<Pico-like>): imports the real skew2_run
# (fake machine / gf180_board), walks the whole plan twice as run() does, decodes frames into the runner's per-mode
# counters and formats the report lines of every mode; then measure() against a UART that floods frames.
import gc
import sys

sys.path.insert(0, ".")    # pico/ (the current directory), as on the board


FLOOD_FRAMES = 40           # stream period (> 16: seq wraps, > 2 x 16 modes); it repeats: an endless flood


class _Fake:
    def __getattr__(self, name):
        return None


class _Pin:
    OUT = 1

    def __init__(self, *a, **kw):
        pass

    def value(self, v=None):
        return 0


class _UART:
    """endless frames: every read(n) returns n bytes (the stream wraps)"""
    stream = b""

    def __init__(self, *a, **kw):
        self.pos = 0

    def any(self):
        return 0

    def read(self, n=None):
        s = _UART.stream
        n = n or len(s)
        out = (s[self.pos:] + s)[:n]
        self.pos = (self.pos + n) % len(s)
        return out


class _Mem:
    def __getitem__(self, a):
        return 0

    def __setitem__(self, a, v):
        pass


_m = _Fake()
_m.Pin, _m.UART, _m.mem32 = _Pin, _UART, _Mem()
_m.PWM = lambda *a, **kw: None
_m.freq = lambda s=None: 0 if s is None else None
sys.modules["machine"] = _m
sys.modules["gf180_board"] = _Fake()
import skew2_run  # noqa: E402
import skew2_decode as sd  # noqa: E402

N_STEPS = 495
if len(sys.argv) > 2:
    sd.set_variant(sys.argv[2])
L_MODES = [m for m in range(sd.N_MODES) if sd.MODES[m][2] == "L"]    # their frames lose a byte (board run 1)
skew2_run.PLAN_FILE = sys.argv[1]
n = sum(1 for _ in skew2_run.plan())
last = None
for f, s, d in skew2_run.plan():
    assert last is None or f > last
    last = f
frames = b""
for m in range(sd.N_MODES):
    data = [(((m + 1) & sd.MODE_MASK) << sd.SEQ_SHIFT) | m] + [0xFF] * sd.NB + [0x34, 0x12]
    crc = 0
    for x in data:
        crc = sd.crc8_bits(crc, x)
    frames += bytes([sd.MAGIC] + data + [crc, sd.TRAIL])
p = sd.Parser()
got = [v for k, v in p.feed(frames) if k == "frame"]
acc = [[1, v["cnt"], v["fail"]] for v in got]
skew2_run.report(10e6, 120_000_000, 12, acc, len(got), 0, 0, sd.N_MODES)
ok = n == N_STEPS and len(got) == sd.N_MODES and all(v["cnt"] == 0x1234 and sum(v["fail"]) == sd.N_TAPS for v in got)


def frame(w):
    m = w % sd.N_MODES
    data = [((w & 0xF) << sd.SEQ_SHIFT) | m] + [0] * sd.NB + [0, 0]
    crc = 0
    for x in data:
        crc = sd.crc8_bits(crc, x)
    fr = bytes([sd.MAGIC] + data + [crc, sd.TRAIL])
    return fr[:-1] if m in L_MODES else fr


# measure() against a flooding UART (seq wraps, ring L frames broken): bounded heap, stops at the frame cap
ngot = len(got)
del frames, got, acc, p
gc.collect()
_st = bytearray()
for _w in range(FLOOD_FRAMES):
    _st += frame(_w)
_UART.stream = bytes(_st)
del _st
fa, acc, nfr, crc, junk = skew2_run.measure(120_000_000, 12, 1)
cap = skew2_run.FRAME_CAP * sd.N_MODES
okm = nfr == cap and all(acc[m][0] for m in range(sd.N_MODES) if m not in L_MODES) and junk > 0
skew2_run.report(fa, 120_000_000, 12, acc, nfr, crc, junk, sd.N_MODES)
print("UPY HEAP", "PASS" if ok and okm else "FAIL", sd.VARIANT, n, "clocks,", ngot, "frames; flood", nfr,
      "frames junk", junk)
