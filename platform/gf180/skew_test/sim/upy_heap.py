# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# upy_heap.py (unix MicroPython, run from pico/ with -X heapsize=<Pico-like>): imports the real skew_run (fake machine
# / gf180_board), walks the whole plan twice as run() does, decodes frames and formats a report line.
import sys

sys.path.insert(0, ".")    # pico/ (the current directory), as on the board


class _Fake:
    def __getattr__(self, name):
        return None


sys.modules["machine"] = _Fake()
sys.modules["gf180_board"] = _Fake()
import skew_run  # noqa: E402
import skew_decode as sd  # noqa: E402

N_STEPS = 495
n = sum(1 for _ in skew_run.plan())
last = None
for f, s, d in skew_run.plan():
    assert last is None or f > last
    last = f
data = [0] + [0xFF] * sd.NB
crc = 0
for x in data:
    crc = sd.crc8_bits(crc, x)
fr = bytes([sd.MAGIC] + data + [crc, sd.TRAIL])
p = sd.Parser()
got = [k for k, v in p.feed(fr * 6)]
cnt = [[0] * sd.N_STK, [0] * sd.N_STK]
line = sd.fmt_counts(cnt[0])
ok = n == N_STEPS and got == ["frame"] * 6
print("UPY HEAP", "PASS" if ok else "FAIL", n, "clocks,", len(got), "frames")
