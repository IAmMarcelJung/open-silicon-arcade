# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# upy_check.py (unix MicroPython, run from pico/ with -X heapsize=<Pico-like>): imports the real ret_run + ret_chain
# (fake machine / gf180_board), builds patterns, decodes frames fed in UART-sized chunks (one corrupted), compares
# and prints a report with an image line, as on the board.
import sys

sys.path.insert(0, ".")    # pico/ (the current directory), as on the board


class _Fake:
    def __getattr__(self, name):
        return self

    def __call__(self, *a, **kw):
        return self


sys.modules["machine"] = _Fake()
sys.modules["gf180_board"] = _Fake()
import ret_run as rr  # noqa: E402
import ret_chain  # noqa: E402,F401 (parsed by MicroPython)
import ret_decode as rd  # noqa: E402
import ret_map as rm  # noqa: E402

CHUNK = 256
SEED_A, SEED_B = 0x11, 0x33
a, b = rm.pattern(SEED_A), rm.pattern(SEED_B)
bad = bytearray(rd.encode(2, 1, False, SEED_A, a))
bad[rm.HDR] ^= 1
stream = rd.encode(1, 1, True, SEED_A, a) + bytes(bad) + rd.encode(3, 1, False, SEED_A, b)
p = rd.Parser()
kinds, frames = [], []
for i in range(0, len(stream), CHUNK):
    for k, v in p.feed(stream[i:i + CHUNK]):
        kinds.append(k)
        if k == "frame":
            frames.append(v)


class _Link:
    crc = junk = 0


n = rr.report("upy", SEED_A, a, frames[-1], _Link())
res = rd.compare(a, b)
ok = (len(frames) == 2 and "crc" in kinds and frames[0]["data"] == a and frames[0]["after_wr"]
      and frames[1]["seq"] == 3 and n == sum(w for _, w, _, _ in res) and n > 0)
print("UPY CHECK", "PASS" if ok else "FAIL", len(frames), "frames,", kinds.count("crc"), "crc,", n, "words changed")
