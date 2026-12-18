# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# upy_heap.py (unix MicroPython, run from pico/ with -X heapsize=<Pico-like>): imports the real loopsw_run (fake
# machine / rp2 / gf180_board), walks the whole plan, builds every content set, decodes frames, formats a sweep line.
import sys

sys.path.insert(0, ".")    # pico/ (the current directory), as on the board


class _Fake:
    def __getattr__(self, name):
        return self

    def __call__(self, *a, **kw):
        return self


sys.modules["machine"] = _Fake()
sys.modules["rp2"] = _Fake()
sys.modules["gf180_board"] = _Fake()
import loopsw_run as lr  # noqa: E402
import loopsw_decode as ld  # noqa: E402
import loopsw_sets as ls  # noqa: E402
import loopsw_map as lm  # noqa: E402
import loopsw_scope as sc  # noqa: E402,F401  (compiles under MicroPython)

N_STEPS = 397
n, last = 0, None
for f, s, d in lr.plan(0, 1e9):
    assert last is None or f > last
    last = f
    n += 1
ws = [ls.words(g, dec) for _, g, dec, _ in ls.SETS]
fr = ld.encode(1, True, False, 1, [(1 << lm.NTAP) - 1, 0], ws[-1])
p = ld.Parser()
got = [k for k, v in p.feed(fr * 6)]
cnt = [ld.fails(v, 0) for k, v in p.feed(fr) if k == "frame"]
line = "".join(lr.TAP_CHARS[min(c, len(lr.TAP_CHARS) - 1)] for c in cnt[0])
ok = n == N_STEPS and got == ["frame"] * 6 and line == "1" * lm.NTAP and len(ws) == len(ls.SETS)
print("UPY HEAP", "PASS" if ok else "FAIL", n, "clocks,", len(got), "frames,", len(ws), "sets")
