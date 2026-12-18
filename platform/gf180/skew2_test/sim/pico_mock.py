#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""pico_mock.py <predict.json> <out dir> <case name> [key=value ...]: run pico/skew2_run.py on the host (fake machine /
gf180_board modules, virtual time) against a fake chip, then tools/skew2_read.py on the printed log, and check that
the reader finds the chip's parameters. Fake chip, per window mode (tools/skew2_map.py MODES):
  tap fail period T = s * D - k * dclk + a + aall * [all chains toggle] + p * L + t * n_term + dring * [ring on]
  (D, dclk, n_term from predict.json at the mode's pad length L); per window a tap fails with probability
  Phi((T - 1000 / f) / SIGMA); ring frequency = model / r, / (1 + droop) while the chains toggle; the edge counter
  counts the ring as sampled at the clock (aliased below 2 x f_ring); the control logic stops above F_INFRA.
Frame seq 0 after each reset carries random stale bits (seq wraps every 16 frames). The UART FIFO holds UART_RXBUF
bytes (the rest is lost); each read costs the Pico DECODE_MS per frame read (board: frames come faster than decoded
above ~5 MHz). fault (comma list): crc = every 7th frame corrupt; lmode = ring L frames lose a byte (board run 1:
the ring disturbs the UART), glitch = every tap of every chain fails at the GLITCH_BANDS clocks, event = the same but
only in modes whose controls change at the window start (not in the v2b twins aL0n / aL3n).
The variant (v2 / v2b) is predict.json's; key variant=<v> must match it. Key call=bands runs skew2_run.bands() (the
band clocks only) instead of the sweep and checks only the twin results."""
import contextlib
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
import skew2_decode as sd  # noqa: E402

SIGMA = 0.3                 # ns: threshold noise
F_INFRA = 13_000_000        # fake control logic limit
SEED = 1
LOAD_MS = 400
POLL_MS = 1
CRC_EVERY = 7
DECODE_MS = 3.0             # Pico time per frame decoded (MicroPython CRC + 72 taps)
UART_RXBUF = 4096           # skew2_run.UART_RXBUF
LMODE_BAD = 0.93            # board run 1: ring L mode frames lost (junk)
GLITCH_BANDS = ((4.22e6, 4.26e6), (5.20e6, 5.22e6), (5.75e6, 5.78e6))   # board run 1: whole-chain fail clocks
EDGE_JITTER = 1             # edges: counter noise per window
MS = 1000.0
NS = 1e9
PIN_RST = 10
PWM_TOP = 0x40050000 + 0x10
DEFAULT_SYS = 125_000_000
HEAP_LIMIT = 96 * 1024      # peak bytes, CPython objects incl. the fake chip's frame buffers (the board check: upy_heap.py)
DEFAULTS = {"s": 1.0, "k": 0.0, "a": 0.0, "aall": 0.0, "p": 0.0, "t": 0.0, "dring": 0.0, "r": 1.0, "droop": 0.0,
            "fault": "", "variant": "v2", "call": "run"}
STR_KEYS = ("fault", "variant", "call")
BIT = {"v2": "bitstreams/skew2.bit", "v2b": "bitstreams/skew2b.bit"}
TWIN_PAIRS = ("aL0", "aL3")
# reader result -> (expected from the chip parameters, tolerance)
CHECKS = {
    "joint_a": (lambda c: c["a"] + c["aall"], 2.0),
    "joint_s": (lambda c: c["s"], 0.01),
    "joint_k": (lambda c: c["k"], 0.12),
    "joint_p": (lambda c: c["p"], 1.0),
    "joint_d_single": (lambda c: -c["aall"], 1.0),
    "joint_d_ring": (lambda c: c["dring"], 1.0),
    "act_single_minus_all": (lambda c: -c["aall"], 1.5),
    "ringV_quiet_ratio": (lambda c: c["r"], 0.005),
    "ringL_quiet_ratio": (lambda c: c["r"], 0.005),
    "ringV_droop": (lambda c: c["droop"], 0.003),
    "ringL_droop": (lambda c: c["droop"], 0.003),
}
CHECK_T = ("term_t", lambda c: c["t"], 1.5)     # only when the chip has a turnaround cost


def mode_L(m):
    tag = sd.MODES[m][0]
    return int(tag[2]) if tag.startswith("aL") else 3


def is_twin(m):
    tag = sd.MODES[m][0]
    return tag.startswith("aL") and tag.endswith("n")


class Chip:
    def __init__(self, pj, c):
        self.c = c
        self.pred = {(p["col"], p["dir"], p["row"], p["L"]): p for p in pj["taps"]}
        self.ring_f = {k: v["f_mhz"] * 1e6 for k, v in pj["rings"].items()}
        self.ms = 0.0
        self.sys = DEFAULT_SYS
        self.top = 0
        self.run_from = None
        self.sent = 0
        self.rng = random.Random(SEED)
        self.nframe = 0
        self.pend = bytearray()

    def fault(self, name):
        return name in self.c["fault"].split(",")

    def f(self):
        return self.sys / (self.top + 1)

    def t_tap(self, m, tap):
        c = self.c
        tag, act, ring = sd.MODES[m]
        p = self.pred[tap + (mode_L(m),)]
        return (c["s"] * p["D"] - c["k"] * p["dclk"] + c["a"] + (c["aall"] if len(act) > 1 else 0.0)
                + c["p"] * p["L"] + c["t"] * p["n_term"] + (c["dring"] if ring else 0.0))

    def edges(self, m):
        tag, act, ring = sd.MODES[m]
        if not ring:
            return 0
        fr = self.ring_f[ring] / self.c["r"] / ((1 + self.c["droop"]) if act else 1.0)
        x = fr / self.f()
        x -= math.floor(x)
        fold = x if x <= 0.5 else 1 - x            # sampled square wave: the alias frequency
        n = round(sd.ACC_CLKS * fold) + self.rng.randint(-EDGE_JITTER, EDGE_JITTER)
        return max(0, min(n, (1 << 14) - 1))

    def frame(self, w):
        m = w % sd.N_MODES
        tclk = NS / self.f()
        act = sd.MODES[m][1]
        bits = []
        for i in sd.SENT_IDX:
            c, d, y = sd.TAPS[i]
            if sd.CHAINS.index((c, d)) not in act:
                bits.append(0)
                continue
            z = (self.t_tap(m, (c, d, y)) - tclk) / SIGMA
            band = any(lo <= self.f() <= hi for lo, hi in GLITCH_BANDS)
            glitch = band and (self.fault("glitch") or (self.fault("event") and not is_twin(m)))
            bits.append(1 if glitch or self.rng.random() < 0.5 * math.erfc(-z / math.sqrt(2)) else 0)
        bits += [0] * (sd.N_STK_SENT - len(bits))
        n = self.edges(m)
        data = [((w & 0xF) << sd.SEQ_SHIFT) | m]
        for b in range(sd.NB):
            data.append(sum(bits[8 * b + j] << j for j in range(8)))
        data += [n & 0xFF, n >> 8]
        if w == 0:                                 # stale: the stickies keep bits from before the reset
            data = [data[0]] + [x | (self.rng.getrandbits(8) & self.rng.getrandbits(8)) for x in data[1:]]
        crc = 0
        for x in data:
            crc = sd.crc8_bits(crc, x)
        fr = bytes([sd.MAGIC] + data + [crc, sd.TRAIL])
        self.nframe += 1
        if self.fault("crc") and self.nframe % CRC_EVERY == 0:
            fr = fr[:3] + bytes([fr[3] ^ 1]) + fr[4:]
        if self.fault("lmode") and sd.MODES[m][2] == "L" and self.rng.random() < LMODE_BAD:
            i = self.rng.randrange(1, len(fr))
            fr = fr[:i] + fr[i + 1:]
        return fr

    def read(self, n=None):
        if self.run_from is not None and self.f() <= F_INFRA:
            per_ms = (sd.WIN_CLKS + sd.N_BYTES * sd.UART_BITS * sd.BAUD_DIV) / self.f() * MS
            done = int((self.ms - self.run_from) / per_ms)
            for w in range(self.sent, done):
                if len(self.pend) >= UART_RXBUF:
                    break                          # FIFO full: the rest is lost
                self.pend += self.frame(w)[:UART_RXBUF - len(self.pend)]
            self.sent = max(self.sent, done)
        n = len(self.pend) if n is None else n
        out = bytes(self.pend[:n])
        self.pend = self.pend[n:]
        self.ms += DECODE_MS * len(out) / sd.N_BYTES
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
                    chip.pend = bytearray()

    class PWM:
        def __init__(self, pin, freq=0, duty_u16=0):
            pass

    class UART:
        def __init__(self, *a, **kw):
            pass

        def any(self):
            return 0

        def read(self, n=None):
            chip.ms += POLL_MS
            return chip.read(n)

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
    pred_path, out, name = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
    c = dict(DEFAULTS)
    for kv in sys.argv[4:]:
        k, v = kv.split("=")
        c[k] = v if k in STR_KEYS else float(v)
    out.mkdir(parents=True, exist_ok=True)
    pj = json.load(open(pred_path))
    if pj.get("variant", "v2") != c["variant"]:
        sys.exit(f"case variant {c['variant']} vs predict.json {pj.get('variant', 'v2')}")
    chip = Chip(pj, c)
    install(chip)
    import skew2_run  # noqa: E402
    skew2_run.PLAN_FILE = str(HERE.parents[1] / "skew_test" / "pico" / skew2_run.PLAN_FILE)
    log = out / f"mock_{name}.sweep.log"
    tracemalloc.start()
    with open(log, "w") as fh, contextlib.redirect_stdout(fh):    # the log on disk: the heap is the runner's
        if c["call"] == "bands":
            skew2_run.bands(BIT[c["variant"]])
        else:
            skew2_run.run(BIT[c["variant"]])
    heap = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    text = log.read_text()
    rd = subprocess.run([sys.executable, "-I", str(HERE.parent / "tools" / "skew2_read.py"), str(log), str(pred_path)],
                        capture_output=True, text=True)
    (out / f"read_{name}.txt").write_text(rd.stdout + rd.stderr)
    got = {k: float(v) for k, v in re.findall(r"^RESULT (\w+)=(-?[\d.]+)$", rd.stdout, re.M)}
    ok, bad = True, []
    checks = dict(CHECKS)
    if chip.fault("lmode"):
        checks = {k: v for k, v in checks.items() if not k.startswith("ringL")}   # few ring L frames survive
    if c["t"]:
        checks = {k: v for k, v in checks.items() if not k.startswith("joint_")}   # the joint fit lacks t
        checks[CHECK_T[0]] = CHECK_T[1:]
    if c["variant"] == "v2b" and (chip.fault("glitch") or chip.fault("event")):
        st = chip.fault("glitch")         # static: the twin bands with its base; event: only the base
        for t in TWIN_PAIRS:
            checks[f"twin_{t}_twin_only"] = (lambda c: 0.0, 0.0)
            if st:
                checks[f"twin_{t}_base_only"] = (lambda c: 0.0, 0.0)
    if c["call"] == "bands":
        checks = {k: v for k, v in checks.items() if k.startswith("twin_")}
    for k, (want, tol) in checks.items():
        if k not in got or abs(got[k] - want(c)) > tol:
            ok = False
            bad.append(f"{k} {got.get(k, 'missing')} want {want(c):.3f}+-{tol}")
    crc_seen = sum(int(x) for x in re.findall(r" crc (\d+) ", text))
    if chip.fault("crc") and not crc_seen:
        ok, bad = False, bad + ["no crc errors counted"]
    if c["variant"] == "v2b" and (chip.fault("glitch") or chip.fault("event")):
        key = "both" if chip.fault("glitch") else "base_only"
        if not all(got.get(f"twin_{t}_{key}", 0) > 0 for t in TWIN_PAIRS):
            ok, bad = False, bad + [f"no twin {key} band clocks"]
    nofr = "NO FRAMES" in text or c["call"] == "bands"
    if not nofr or heap > HEAP_LIMIT:
        ok, bad = False, bad + [f"no-frame steps shown {nofr}, heap {heap // 1024} KB"]
    print(f"mock {name}: sweep {chip.ms / MS:.0f} s board time; runner peak heap {heap // 1024} KB (limit "
          f"{HEAP_LIMIT // 1024}); crc errors {crc_seen}; " + (", ".join(f"{k} {v:.3f}" for k, v in got.items()
                                                                     if k in checks)))
    print("PASS" if ok else "FAIL: " + "; ".join(bad))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
