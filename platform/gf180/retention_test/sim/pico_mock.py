#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""pico_mock.py <out dir> [FAULT]: run pico/ret_run.py on the host (fake machine / time / gf180_board modules, virtual
time) against a fake chip, then tools/ret_read.py on the printed log, and check both against the fault.
Fake chip: memories with random power-up contents; retention.bit answers the UART commands as the RTL does (only
while configured, clocked and out of reset; counters cleared by the reset release).
FAULT: none (everything retained), blank (blank.bit writes X4Y12 words 2..5 to 0xF: write), foreign (skew2 sets X4Y12
word 2 to 1: one word; lcd_test zeroes X8Y12 0..63: write), decay (each 1 s with the clock stopped flips FLIPS_PER_S
single SRAM bits: flip), crc (the control_idle frame corrupted: NO FRAME, rest unchanged), nowrite (writes dead: the
runner stops after the control write FAIL); chain (no fault, pico/ret_chain.py: every chain UNCHANGED)."""
import contextlib
import io
import json
import random
import subprocess
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "pico"))
import ret_map as rm  # noqa: E402
import ret_decode as rd  # noqa: E402

SEED = 3
PIN_CLK, PIN_RST = 0, 10
UART_CHUNK = 512
BLANK_WORDS = range(2, 6)
X4Y12 = (5, 1)                     # unit, nibble
X8Y12_UNIT = rm.NRP + rm.NSR - 1
LCD_ZERO = range(64)
FLIPS_PER_S = 3
CRC_SCEN_READ = 2                  # the n-th read command (0 = powerup): control_idle
MS_PER_FRAME = 105


class Chip:
    def __init__(self, fault):
        self.rng = random.Random(SEED)
        self.mem = bytearray(self.rng.getrandbits(8) for _ in range(rm.DATA_BYTES))
        self.fault = fault
        self.cfg = None
        self.clk = 0
        self.rst = 0
        self.ms = 0
        self.out = bytearray()
        self.reads = 0
        self.seq = self.wcnt = self.seed = 0

    # --- board actions
    def load(self, path, hold):
        name = path.rsplit("/", 1)[-1]
        if PIN_RST in hold:
            self.set_rst(hold[PIN_RST])
        self.cfg = name
        self.clk = 1
        if self.fault == "blank" and name == "blank.bit":
            u, n = X4Y12
            for a in BLANK_WORDS:
                self.poke(u, n, a, rm.NIB_MASK)
        if self.fault == "foreign" and name == "skew2.bit":
            self.poke(*X4Y12, 2, 1)
        if self.fault == "foreign" and name == "lcd_test.bit":
            for a in LCD_ZERO:
                self.mem[rm.unit_base(X8Y12_UNIT) + a] = 0

    def poke(self, u, n, a, v):
        i = rm.unit_base(u) + a
        sh = rm.NIB * n
        self.mem[i] = (self.mem[i] & ~(rm.NIB_MASK << sh) & rm.BYTE_MASK) | v << sh

    def sleep(self, ms):
        if not self.clk and self.fault == "decay":
            for _ in range(FLIPS_PER_S * ms // 1000):
                i = rm.RF_BYTES + self.rng.randrange(rm.NSR * rm.SR_WORDS)
                self.mem[i] ^= 1 << self.rng.randrange(8)
        self.ms += ms

    def set_rst(self, v):
        if v and not self.rst:
            self.seq = self.wcnt = self.seed = 0
        self.rst = v

    def alive(self):
        return self.cfg == "retention.bit" and self.clk and self.rst

    # --- UART
    def cmd(self, b):
        if not self.alive():
            return
        b = list(b)
        after = False
        if b == [rm.CMD_W, b[1] if len(b) > 1 else -1, ~b[1] & rm.BYTE_MASK if len(b) > 1 else -1]:
            if self.fault != "nowrite":
                self.mem[:] = rm.pattern(b[1])
            self.wcnt += 1
            self.seed = b[1]
            after = True
        elif b != [rm.CMD_R, rm.R_KEY]:
            return
        else:
            self.reads += 1
        self.seq += 1
        f = bytearray(rd.encode(self.seq, self.wcnt, after, self.seed, self.mem))
        if self.fault == "crc" and not after and self.reads == CRC_SCEN_READ + 1:
            f[rm.HDR] ^= 1
        self.out += f
        self.ms += MS_PER_FRAME


def fake_modules(chip):
    t = types.ModuleType("time")
    t.ticks_ms = lambda: chip.ms
    t.ticks_diff = lambda a, b: a - b
    t.sleep_ms = chip.sleep
    t.sleep = lambda s: chip.sleep(int(s * 1000))

    m = types.ModuleType("machine")

    class Pin:
        OUT, IN = 1, 0

        def __init__(self, pid, mode=None, pull=None, value=None):
            self.id = pid
            if value is not None:
                self.value(value)

        def value(self, v=None):
            if v is None:
                return 0
            if self.id == PIN_RST:
                chip.set_rst(v)
            if self.id == PIN_CLK:
                chip.clk = 0

    class UART:
        def __init__(self, *a, **k):
            pass

        def any(self):
            return len(chip.out)

        def read(self):
            if not chip.out:
                return None
            d = bytes(chip.out[:UART_CHUNK])
            del chip.out[:UART_CHUNK]
            return d

        def write(self, b):
            chip.cmd(b)

    class PWM:
        def __init__(self, pin, **k):
            pass

        def deinit(self):
            chip.clk = 0

    m.Pin, m.UART, m.PWM = Pin, UART, PWM

    g = types.ModuleType("gf180_board")
    g.PIN_CLK = PIN_CLK
    g.load = chip.load

    def set_clock(f):
        chip.clk = 1
        return f
    g.set_clock = set_clock
    return {"time": t, "machine": m, "gf180_board": g}


def expect(fault, log, rep):
    """errors of the runner log + ret_read JSON vs the fault"""
    errs = []
    scen = {k: v for k, v in rep.items()}
    changed = {k for k, v in scen.items() if v["summary"].startswith("CHANGED")}
    if fault == "nowrite":
        if "write control seed 11: FAIL" not in log or set(scen) != {"control_write"}:
            errs.append("nowrite: runner must stop after the control write FAIL")
        return errs
    want_names = {"control_read", "control_idle", "control_rst", "reload", "blank", "skew2", "lcd_test", "stop1",
                  "stop10"}
    if set(scen) != want_names:
        errs.append(f"scenarios {sorted(scen)}")
    want = {"none": {}, "crc": {}, "blank": {"blank": {"X4Y12": "write"}},
            "foreign": {"skew2": {"X4Y12": None}, "lcd_test": {"X8Y12": "write"}},
            "decay": {"stop1": {}, "stop10": {}}}[fault]
    for name, v in scen.items():
        mems = {k: r["verdict"] for k, r in v["memories"].items()}
        if fault == "decay" and name.startswith("stop"):
            if not mems or any(x != "flip" or not k.startswith("X8") for k, x in mems.items()):
                errs.append(f"{name}: {mems}, want SRAM flips")
            continue
        w = want.get(name, {})
        if set(mems) != set(w) or any(w[k] and w[k] != mems[k] for k in w):
            errs.append(f"{name}: {mems}, want {w}")
        if (name in changed) != bool(w):
            errs.append(f"{name}: summary {v['summary'][:40]}")
    if fault == "crc" and "scen control_idle seed 11: NO FRAME (crc 1" not in log:
        errs.append("crc: control_idle must be NO FRAME with crc 1")
    return errs


def expect_chain(rep):
    import ret_chain
    want = {c[0] for c in ret_chain.CHAINS}
    bad = {k for k, v in rep.items() if not v["summary"].startswith("UNCHANGED")}
    return ([f"chains {sorted(rep)}"] if set(rep) != want else []) + [f"{k} changed" for k in sorted(bad)]


def main():
    out = Path(sys.argv[1])
    fault = sys.argv[2] if len(sys.argv) > 2 else "none"
    out.mkdir(parents=True, exist_ok=True)
    chip = Chip("none" if fault == "chain" else fault)
    sys.modules.update(fake_modules(chip))
    if fault == "chain":
        import ret_chain as runner
    else:
        import ret_run as runner
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        runner.run()
    log = buf.getvalue()
    (out / "run.log").write_text(log)
    r = subprocess.run([sys.executable, "-I", str(HERE.parent / "tools" / "ret_read.py"), str(out / "run.log"),
                        "--json", str(out / "read.json")], capture_output=True, text=True)
    (out / "read.txt").write_text(r.stdout + r.stderr)
    if r.returncode:
        print(f"MOCK FAIL: ret_read exit {r.returncode}")
        sys.exit(1)
    rep = json.load(open(out / "read.json"))
    errs = expect_chain(rep) if fault == "chain" else expect(fault, log, rep)
    if errs:
        print("MOCK FAIL (%s):\n  %s" % (fault, "\n  ".join(errs)))
        sys.exit(1)
    print(f"MOCK PASS ({fault}): {log.count('scen ')} scenarios, {log.count(": CHANGED")} changed")


main()
