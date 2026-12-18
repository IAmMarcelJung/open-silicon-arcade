#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""pico_mock.py <predict.json> <out dir> [DELTA_NS [FAULT]]: run pico/loopsw_run.py on the host (fake machine / rp2 /
time / gf180_board modules, virtual time) against a fake chip, then tools/loopsw_read.py on the printed log, and check
both against the fake chip.
Fake chip: RegFile with random power-up contents, written by the UART commands as the RTL does (not while rst_n is
low); loop edges/s = the model rates of the set whose words it holds (predict.json "loop") x S_LOOP, other contents
POWERUP_RATE on BD0; probe pads count only with pen = 1, XORed with the inject wave. Ruler tap k fails per window with
probability Phi((T - 1000 / f) / SIGMA), T = S_RULER x model T (c = 0) + DELTA_NS on the near ruler while ring_all runs.
FAULT: nowrite (W_en dead: every write must read back FAIL), upset (the contents change during the ON sweep: the
runner must report CHANGED), crc (every 7th frame corrupted: counted, the onsets still found).
FAULT scope: pico/loopsw_scope.py instead: show() per content set (write ok, probes on, edges/s = the chip's), clock(),
freeze(), stop() (reset low, pads off). A registered package's predict.json ("loop_reg"): rates = rises per clk x clk."""
import contextlib
import io
import json
import math
import random
import re
import subprocess
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "pico"))
import loopsw_map as lm  # noqa: E402
import loopsw_decode as ld  # noqa: E402
import loopsw_sets as ls  # noqa: E402

SEED = 1
SIGMA = 0.3                  # ns
S_RULER = 1.04
S_LOOP = 0.9
POWERUP_RATE = 11_000_000
F_CTRL = 12_500_000          # fake control logic limit
POLL_US = 1000
TICK_US = 20                 # virtual time per ticks_us() call (count() busy-waits on it)
CRC_EVERY = 7
RATE_TOL = 0.02
REL_TOL = 0.005              # mean relative ON-OFF of a ruler vs the fake effect
PWM_BASE = 0x40050000
SLICE_STRIDE = 0x14
CSR, CTR, TOP = 0x00, 0x08, 0x10
CTR_MASK = 0xFFFF
PROBE_SLICES = {5: "A", 6: "B"}   # GP11 = PWM5 B, GP13 = PWM6 B
PIN_RST = 10
N_STILL = 2                  # still sets checked with the inject wave
PROBE_PADS = ("A", "B")
DEFAULT_SYS = 125_000_000
NS = 1e9
US = 1e6


class Chip:
    def __init__(self, pred, delta, fault):
        self.rng = random.Random(SEED)
        self.mem = [self.rng.getrandbits(4) for _ in range(lm.RF_WORDS)]
        self.powerup = list(self.mem)
        self.pred, self.delta, self.fault = pred, delta, fault
        self.us = 0.0
        self.sys, self.top = DEFAULT_SYS, 0
        self.run_from = None
        self.sent = 0
        self.wptr, self.wcnt, self.pen, self.psel = lm.RF_WORDS, 0, False, False
        self.inject = 0.0
        self.ctr_start = {}
        self.nframe = 0
        self.upset_done = False
        self.sweep_on = False
        self.taps = {r: [t["T"]["0.0"] * S_RULER for t in pred["taps"][r]] for r, *_ in lm.RULERS}
        self.names = {tuple(ls.words(g, dec)): name for name, g, dec, _ in ls.SETS}

    def f(self):
        return self.sys / (self.top + 1)

    def set_name(self):
        return self.names.get(tuple(self.mem))

    def rates(self):
        name = self.set_name()
        if name is None:
            return {"BD0": POWERUP_RATE, "BD1": 0, "BD3": 0}
        if "loop_reg" in self.pred:
            return {b: v * self.f() for b, v in self.pred["loop_reg"]["sets"][name][0]["rise_per_clk"].items()}
        return {b: v * S_LOOP for b, v in self.pred["loop"][name][0]["rise_per_s"].items()}

    def pin_rate(self, probe):
        if not self.pen:
            return 0.0
        r = self.rates()
        x = r["BD0"] if probe == "A" else r["BD3" if self.psel else "BD1"]
        return x if x else self.inject

    # UART: commands in, frames out
    def rx(self, data):
        if self.run_from is None:
            return
        for b in data:
            if self.wptr < lm.RF_WORDS:
                if self.fault != "nowrite":
                    self.mem[self.wptr] = b & lm.WORD_MASK
                self.wptr += 1
                if self.wptr == lm.RF_WORDS:
                    self.wcnt = (self.wcnt + 1) % ld.WCNT_MOD
            elif b == lm.CMD_WRITE:
                self.wptr = 0
            elif b & ~(lm.CFG_PEN | lm.CFG_PSEL) == lm.CMD_CFG:
                self.pen, self.psel = bool(b & lm.CFG_PEN), bool(b & lm.CFG_PSEL)

    def frame(self, w):
        tclk = NS / self.f()
        on = self.set_name() == ls.ON
        stk = []
        for r, *_ in lm.RULERS:
            bits = 0
            for k, t in enumerate(self.taps[r]):
                t += self.delta if on and r == lm.RULERS[0][0] else 0.0
                p = 0.5 * math.erfc(-((t - tclk) / SIGMA) / math.sqrt(2))
                bits |= (self.rng.random() < p) << k
            if w == ld.SEQ_STALE:
                bits |= self.rng.getrandbits(lm.NTAP)
            stk.append(bits)
        if self.fault == "upset" and on and self.sweep_on and not self.upset_done and w == 2:
            self.mem[0] ^= 1
            self.upset_done = True
        fr = ld.encode(w, self.pen, self.psel, self.wcnt, stk, self.mem)
        self.nframe += 1
        if self.fault == "crc" and self.nframe % CRC_EVERY == 0:
            fr = fr[:lm.IDX_STK] + bytes([fr[lm.IDX_STK] ^ 1]) + fr[lm.IDX_STK + 1:]
        return fr

    def read(self):
        if self.run_from is None or self.f() > F_CTRL:
            return None
        per_us = (lm.WIN_CLKS + lm.N_BYTES * lm.UART_BITS * lm.BAUD_DIV) / self.f() * US
        done = int((self.us - self.run_from) / per_us)
        out = b"".join(self.frame(w) for w in range(self.sent, done))
        self.sent = done
        return out or None


def install(chip):
    t = types.ModuleType("time")

    def adv(us):
        chip.us += us
    t.sleep_ms = lambda n: adv(n * 1000)
    t.sleep_us = adv
    t.ticks_ms = lambda: int(chip.us // 1000)

    def ticks_us():
        adv(TICK_US)
        return int(chip.us)
    t.ticks_us = ticks_us
    t.ticks_diff = lambda a, b: a - b
    sys.modules["time"] = t

    m = types.ModuleType("machine")

    class Pin:
        OUT, IN, PULL_DOWN = 1, 0, 2

        def __init__(self, n, mode=None, pull=None, value=None):
            self.n = n
            if value is not None:
                self.value(value)

        def value(self, v=None):
            if self.n == PIN_RST and v is not None:
                if v and chip.run_from is None:
                    chip.run_from, chip.sent = chip.us, 0
                    chip.wptr, chip.wcnt, chip.pen, chip.psel = lm.RF_WORDS, 0, False, False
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
            adv(POLL_US)
            return chip.read()

        def write(self, data):
            chip.rx(data)

    class Mem:
        def __getitem__(self, a):
            sl, off = divmod(a - PWM_BASE, SLICE_STRIDE)
            if off == CTR and sl in PROBE_SLICES and sl in chip.ctr_start:
                return int((chip.us - chip.ctr_start[sl]) / US * chip.pin_rate(PROBE_SLICES[sl])) & CTR_MASK
            return 0

        def __setitem__(self, a, v):
            sl, off = divmod(a - PWM_BASE, SLICE_STRIDE)
            if sl == 0 and off == TOP:
                chip.top = v
            elif sl in PROBE_SLICES and off == CSR:
                if v:
                    chip.ctr_start[sl] = chip.us
                else:
                    chip.ctr_start.pop(sl, None)

    def freq(s=None):
        if s is None:
            return chip.sys
        chip.sys = s
    m.Pin, m.PWM, m.UART, m.mem32, m.freq = Pin, PWM, UART, Mem(), freq
    sys.modules["machine"] = m

    rp2 = types.ModuleType("rp2")

    class PIO:
        OUT_LOW = 0

    class StateMachine:
        def __init__(self, sm, prog, freq=0, set_base=None):
            self.hz = freq / 2

        def active(self, on):
            chip.inject = self.hz if on else 0.0
    rp2.PIO, rp2.StateMachine = PIO, StateMachine
    rp2.asm_pio = lambda **kw: (lambda f: f)
    sys.modules["rp2"] = rp2

    b = types.ModuleType("gf180_board")
    b.PIN_CLK = 0

    def load(path, hold=None, clk=None, before=None):
        chip.run_from = None
    b.load = load
    b.set_clock = lambda f: f
    sys.modules["gf180_board"] = b


def scope(chip, out):
    """FAULT scope: loopsw_scope.show / clock / freeze / stop against the fake chip"""
    import loopsw_scope as sc
    import loopsw_run as lr
    errs = []
    buf = io.StringIO()
    bit = sc.BIT_REG if "loop_reg" in chip.pred else sc.BIT
    with contextlib.redirect_stdout(buf):
        for name, *_ in ls.SETS:
            for psel in (0, 1):
                ok = sc.show(name, psel, bit)
                if not ok or not chip.pen or chip.psel != bool(psel) or chip.set_name() != name:
                    errs.append(f"show {name} psel {psel}: ok {ok}, pen {chip.pen}, set {chip.set_name()}")
            r = chip.rates()
            got = [ln for ln in buf.getvalue().splitlines() if ln.startswith("edges/s")][-1]
            meas = {b: int(v) for b, v in re.findall(r"(BD\d) (\d+)/s", got)}
            if sorted(meas) != sorted(r) or any(abs(meas[b] - r[b]) > RATE_TOL * max(r[b], 1) for b in r):
                errs.append(f"{name}: {got}, chip {r}")
        sc.show(None, bit=bit)
        f = sc.clock(lr.SAFE_DIV // 2)
        if abs(f - chip.f()) > 1 or abs(chip.f() - lr.SYS_DEFAULT / (lr.SAFE_DIV // 2)) > 1:
            errs.append(f"clock: {f} Hz, chip {chip.f()} Hz")
        sc.freeze()
        sc.stop()
        if chip.run_from is not None:
            errs.append("stop: reset not low")
    (out / "mock_scope.log").write_text(buf.getvalue())
    if "NOT ACKNOWLEDGED" in buf.getvalue() or "FAIL" in buf.getvalue():
        errs.append("show printed a failure")
    print(("PASS" if not errs else "FAIL: " + "; ".join(errs)) +
          f" (scope: {len(ls.SETS)} sets x 2 psel, board time {chip.us / US:.0f} s)")
    return 1 if errs else 0


def main():
    pred_path, out = Path(sys.argv[1]), Path(sys.argv[2])
    delta = float(sys.argv[3]) if len(sys.argv) > 3 else 0.0
    fault = sys.argv[4] if len(sys.argv) > 4 else ""
    pred = json.load(open(pred_path))
    chip = Chip(pred, delta, fault)
    install(chip)
    if fault == "scope":
        return scope(chip, out)
    import loopsw_run as lr
    orig = lr.sweep

    def sweep(phase, *a):
        chip.sweep_on = phase == "ON"
        return orig(phase, *a)
    lr.sweep = sweep
    lr.PLAN_FILE = str(HERE.parent / "pico" / lr.PLAN_FILE)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        lr.run()
    log = out / "mock_run.log"
    log.write_text(buf.getvalue())
    rd = subprocess.run([sys.executable, "-I", str(HERE.parent / "tools" / "loopsw_read.py"), str(log), str(pred_path),
                         "--json", str(out / "mock_read.json")], capture_output=True, text=True)
    (out / "mock_read.txt").write_text(rd.stdout + rd.stderr)
    if rd.returncode:
        print("FAIL: loopsw_read.py:", rd.stderr.strip().splitlines()[-1:])
        return 1
    res = json.load(open(out / "mock_read.json"))
    errs = []
    if f"contents {''.join('%x' % w for w in chip.powerup)}" not in buf.getvalue():
        errs.append("power-up contents not reported")
    for name, g, dec, _ in ls.SETS:
        s = res["loop"].get(name)
        want_write = "FAIL" if fault == "nowrite" else "ok"
        if s is None or s["write"] != want_write:
            errs.append(f"set {name}: write {s and s['write']}, want {want_write}")
            continue
        if fault == "nowrite":
            continue
        for b, v in pred["loop"][name][0]["rise_per_s"].items():
            if abs(s["rate"].get(b, 0) - v * S_LOOP) > RATE_TOL * max(v * S_LOOP, 1):
                errs.append(f"set {name} {b}: {s['rate'].get(b)} /s, chip {v * S_LOOP:.0f}")
    inj = sum(ln.count(" ok") for ln in buf.getvalue().splitlines() if ln.startswith("  inject"))
    want_inj = N_STILL * len(PROBE_PADS) * len(lr.INJECT_HZ + lr.INJECT_INFO_HZ)
    if fault != "nowrite" and inj != want_inj:
        errs.append(f"inject: {inj} ok readings, want {want_inj}")
    if fault == "upset":
        if "sweep ON end: contents CHANGED" not in buf.getvalue():
            errs.append("upset not reported")
    elif fault != "nowrite":
        v = res.get("verdict")
        near, far = lm.RULERS[0][0], lm.RULERS[1][0]
        sm = res["summary"]
        taps = [x for x in chip.taps[near] if x > NS / F_CTRL]
        fake = sum(delta / x for x in taps) / len(taps)
        if abs(sm[near]["on_off"] - fake) > REL_TOL or abs(sm[far]["on_off"]) > REL_TOL:
            errs.append(f"ON-OFF near {sm[near]['on_off']:+.4f} far {sm[far]['on_off']:+.4f}, fake {fake:+.4f} / 0")
        want_v = "DISTURBED" if delta else "no effect"
        if not v or v["verdict"] != want_v:
            errs.append(f"verdict {v and v['verdict']}, want {want_v}")
    print(("PASS" if not errs else "FAIL: " + "; ".join(errs)) +
          f" (delta {delta} ns, fault {fault or 'none'}, board time {chip.us / US:.0f} s)")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
