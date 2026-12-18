#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""pico_mock.py: run pico/{flash_pmod,doom_start}.py on the host with fake machine modules, a W25Q128JV model and an
APS6404L ID model behind GP8 (decoder Pmod loader). The chips see every SCK edge on the four SD lines as the loader
drives them (lines(), = flash_loader_top), so QPI framing and exact clock counts count. Stuck states a Doom run (or a
load) can leave: flash in QPI, in continuous read (EBh, M = Ax), in power-down; PSRAM in QPI. Strict: a QPI command
counts only from a frame of exactly its clocks (FFh / F5h in 2 SCK)."""
import os
import sys
import tempfile
import time
import types
from pathlib import Path

PICO = Path(__file__).resolve().parents[2] / "pico"
CS, QPI_EXIT, RAM_SEL, BUSY, CPU_RST, CLK = 13, 9, 8, 3, 10, 0
SCK, MOSI = 10, 11
SECTOR, PAGE, SIZE = 4096, 256, 1 << 24
IMAGE = bytes((i * 7 + (i >> 9)) & 0xFF for i in range(3 * SECTOR + 1234))


def lines(mosi, qx):
    """SD0..3 from the loader (flash_loader_top): qpi_exit high = QPI framing SD3 = SD1 = MOSI, SD2 = SD0 = 1; else SD0 =
    MOSI, SD1 released (reads 1), SD2 = SD3 = 1."""
    return (mosi | qx, mosi if qx else 1, 1, mosi | (not qx))


class Chip:
    """clock-level frame: SD lines per SCK rising edge between CS low and high."""
    qpi = False

    def start(self):
        self.clk = []

    def clock(self, sd):
        self.clk.append(sd)

    def tx(self):
        """bytes so far: SPI = SD0, 8 SCK per byte; QPI = SD3..0, 2 SCK per byte."""
        if self.qpi:
            nib = [d[3] << 3 | d[2] << 2 | d[1] << 1 | d[0] for d in self.clk]
            return bytes(nib[i] << 4 | nib[i + 1] for i in range(0, len(nib) - 1, 2))
        bits = [d[0] for d in self.clk]
        return bytes(int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits) - 7, 8))

    def stop(self):
        clk, t = len(self.clk), self.tx()
        self.nib = [d[3] << 3 | d[2] << 2 | d[1] << 1 | d[0] for d in self.clk]
        self.clk = None
        self.frame(clk, t)


class Flash(Chip):
    def __init__(self, jedec=(0xEF, 0x70, 0x18), qpi=False, drop=False, cont=False, pd=False):
        self.mem, self.jedec, self.qpi, self.drop = bytearray(b"\xff" * (1 << 16)), jedec, qpi, drop
        self.cont, self.pd, self.rst_en, self.resets = cont, pd, False, 0
        self.sr2, self.wel, self.erases, self.programs, self.clk = 0, 0, 0, 0, None

    def read(self, n):
        if self.qpi or self.cont or self.pd:
            return b"\xff" * n                        # SD1 not driven
        t = self.tx()
        c = t[0]
        if c == 0x9F:
            return bytes(self.jedec[:n])
        if c == 0x05:
            return bytes([0]) * n
        if c == 0x35:
            return bytes([self.sr2]) * n
        if c == 0x03:
            a = int.from_bytes(t[1:4], "big")
            return bytes(self.mem[a:a + n])
        raise AssertionError("read after command %02x" % c)

    def frame(self, clk, t):
        if not clk:
            return
        if self.cont:                                  # frame = address (6 SCK) + mode (2 SCK), no command
            if clk >= 8 and (self.nib[6] << 4 | self.nib[7]) & 0x30 != 0x20:
                self.cont = False
            return
        if self.pd:                                    # power-down: only release (ABh)
            if clk == (2 if self.qpi else 8) and t[0] == 0xAB:
                self.pd = False
            return
        if self.qpi:
            if clk == 2 and t[0] == 0xFF:
                self.qpi = False
            return
        if clk % 8:
            return                                     # partial byte: no command
        c = t[0]
        if self.rst_en and c == 0x99 and clk == 8:
            self.resets += 1
        self.rst_en = c == 0x66 and clk == 8
        if c == 0xB9:
            self.pd = True
        elif c == 0x06:
            self.wel = 1
        elif c in (0x20, 0x02, 0x31):
            assert self.wel, "write command without write enable"
            self.wel = 0
            if c == 0x31:
                self.sr2 = t[1]
                return
            a = int.from_bytes(t[1:4], "big")
            if c == 0x20:
                assert a % SECTOR == 0
                self.mem[a:a + SECTOR] = b"\xff" * SECTOR
                self.erases += 1
            else:
                d = t[4:]
                assert a % PAGE + len(d) <= PAGE, "page wrap"
                for i, x in enumerate(d):
                    self.mem[a + i] &= x
                self.programs += 1
                if self.drop:
                    self.mem[a] ^= 1


class Psram(Chip):
    def __init__(self, ident=b"\x0d\x5d", qpi=False):
        self.ident, self.qpi, self.cmds, self.clk = ident, qpi, [], None

    def read(self, n):
        if self.qpi:
            return b"\xff" * n
        t = self.tx()
        assert t[0] == 0x9F and len(t) == 4, "PSRAM read ID wants 9F + 3 address bytes"
        return self.ident[:n]

    def frame(self, clk, t):
        if self.qpi:
            if clk == 2 and t[0] == 0xF5:
                self.qpi = False
            return
        if clk and not clk % 8:
            self.cmds.append(t[0])
            self.qpi |= t[0] == 0x35


def chip():
    return psram if Pin.state.get(RAM_SEL) else flash


class Pin:
    IN, OUT = 0, 1
    state, log = {}, []

    def __init__(self, n, mode=None, value=None):
        self.n = n
        if value is not None:
            self.value(value)

    def value(self, v=None):
        if v is None:
            return 0                                  # fpga_busy low
        old = Pin.state.get(self.n)
        Pin.state[self.n] = v
        Pin.log.append((self.n, v))
        if self.n == CS and old != v:
            c = chip()
            c.start() if v == 0 else c.clk is not None and c.stop()
        if self.n == SCK and old == 0 and v == 1 and Pin.state.get(CS) == 0:
            chip().clock(lines(Pin.state.get(MOSI, 0), Pin.state.get(QPI_EXIT, 0)))
        if self.n == RAM_SEL:
            assert Pin.state.get(CS) != 0, "chip select moved during a transfer"


class SPI:
    MSB = 0
    config = b""

    def __init__(self, i, **k):
        self.i = i

    def write(self, d):
        if self.i:
            self.clocks(d)
        else:
            SPI.config += bytes(d)

    def readinto(self, b):
        b[:] = chip().read(len(b))
        self.clocks(bytes(len(b)))                      # MOSI 0 while reading

    @staticmethod
    def clocks(d):
        assert Pin.state.get(CS) == 0, "SPI transfer with CS high"
        c, qx = chip(), Pin.state.get(QPI_EXIT, 0)
        for x in bytes(d):
            for i in range(7, -1, -1):
                c.clock(lines(x >> i & 1, qx))


class PWM:
    last = 0

    def __init__(self, pin, freq, duty_u16):
        PWM.last = freq

    def freq(self):
        return PWM.last


m = types.ModuleType("machine")
m.Pin, m.SPI, m.PWM = Pin, SPI, PWM
sys.modules["machine"] = m
time.sleep_ms = time.sleep_us = lambda t: None
time.ticks_ms = lambda: int(time.monotonic() * 1000)
time.ticks_diff = lambda a, b: a - b
sys.path.insert(0, str(PICO))
sys.dont_write_bytecode = True
flash, psram = Flash(), Psram()
import doom_start  # noqa: E402
import flash_pmod  # noqa: E402

tmp = tempfile.TemporaryDirectory()
os.chdir(tmp.name)
Path("flash_loader.bit").write_bytes(bytes(range(64)))
Path("doom_dec.bit").write_bytes(bytes(range(32)))
Path("image.bin").write_bytes(IMAGE)


def fails(text):
    try:
        flash_pmod.run("image.bin")
    except RuntimeError as e:
        assert text in str(e), e
        return
    raise AssertionError("no error: " + text)


flash = Flash(qpi=True)                                # as a Doom run leaves it, quad enable 0
assert flash_pmod.run("image.bin") and flash.mem[:len(IMAGE)] == IMAGE
assert psram.cmds == [0x66, 0x99, 0x9F], ("PSRAM gets reset + read ID only", psram.cmds)
assert flash.erases == 4 and flash.programs == 4 * SECTOR // PAGE and flash.sr2 & 2
assert SPI.config == bytes(range(64)), "configuration bytes"
assert flash_pmod.run("image.bin") and flash.erases == 4, "unchanged sectors are written again"
flash.mem[SECTOR + 5] ^= 0x10
assert flash_pmod.run("image.bin") and flash.erases == 5, "one changed sector"
flash = Flash(jedec=(0xFF, 0xFF, 0xFF))
fails("not a W25Q128JV")
flash = Flash(drop=True)
fails("verify failed")

flash, psram = Flash(), Psram()
assert flash_pmod.check() and flash.erases == 0 and psram.cmds == [0x66, 0x99, 0x9F], "check() writes nothing"
psram = Psram(ident=b"\xff\xff")                       # bridge missing
assert not flash_pmod.check(), "PSRAM FAIL not reported"
assert flash_pmod.run("image.bin") and flash.mem[:len(IMAGE)] == IMAGE, "flash written despite a PSRAM FAIL"
flash = Flash(jedec=(0xFF, 0xFF, 0xFF))
assert not flash_pmod.check(), "flash FAIL not reported"

# stuck states a Doom run / a load can leave: each recovers without a power cycle
for f, p, what in ((Flash(qpi=True), Psram(qpi=True), "Doom: both in QPI"),
                   (Flash(qpi=True, cont=True), Psram(qpi=True), "flash QPI + continuous read"),
                   (Flash(cont=True), Psram(), "flash SPI continuous read"),
                   (Flash(pd=True), Psram(), "flash power-down"),
                   (Flash(qpi=True), Psram(), "PSRAM already in SPI")):
    flash, psram = f, p
    assert flash_pmod.check(), what
    assert not (flash.qpi or flash.cont or flash.pd or psram.qpi) and flash.resets == 1, what
    assert psram.cmds == [0x66, 0x99, 0x9F], (what, psram.cmds)
flash, psram = Flash(qpi=True), Psram(qpi=True)
assert flash_pmod.run("image.bin") and flash.mem[:len(IMAGE)] == IMAGE, "write after Doom"

# strict model: the old exit (FFh as one 8-SCK frame on all four lines) leaves a QPI flash in QPI, F5h needs SD3 low
flash = Flash(qpi=True)
fl = flash_pmod.Flash()
fl.quad(b"\xff" * 4)
assert flash.qpi, "8-SCK FFh counted"
fl.quad(flash_pmod.QPI_EXIT_ROM)
assert not flash.qpi, "2-SCK FFh not taken"
psram = Psram(qpi=True)
fl.ram.value(1)
fl.quad(b"\xff")
assert psram.qpi, "FFh exits PSRAM QPI"
fl.quad(flash_pmod.QPI_EXIT_RAM)
assert not psram.qpi, "F5h not taken"
fl.ram.value(0)

Pin.log.clear()
doom_start.run("doom_dec.bit")
rst = [v for n, v in Pin.log if n == CPU_RST]
assert rst == [0, 1] and PWM.last == 125_000_000 // 24, (rst, PWM.last)
doom_start.run("doom_dec.bit", 25)
assert PWM.last == 125_000_000 // 25, PWM.last
for args, k in (((22,), {}), ((23,), {}), ((), {"divs": (26,)}), ((), {"divs": (1,)}), ((), {"divs": (24.0,)})):
    try:
        doom_start.run("doom_dec.bit", *args, **k)
        raise AssertionError("bad divisor accepted: %s %s" % (args, k))
    except ValueError:
        pass
Path("other.bit").write_bytes(bytes(range(32)))
try:
    doom_start.run("other.bit")
    raise AssertionError("unknown bitstream started without divs=")
except ValueError:
    pass
doom_start.run("other.bit", divs=(20, 24))
assert PWM.last == 125_000_000 // 20, PWM.last
doom_start.run("other.bit", 24, divs=(20, 24))
assert PWM.last == 125_000_000 // 24, PWM.last
print("MOCK PASS")
