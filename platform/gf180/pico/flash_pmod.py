# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# flash_pmod (MicroPython on the board RP2040): write an image to the QSPI Pmod flash (W25Q128JV) through the
# flash_loader bitstream, streamed from the PC (README.md). Unchanged sectors are skipped; every written sector is read
# back, then the whole image again (sha256). First both chips identify themselves (PASS / FAIL per chip; decoder Pmod
# loader: GP8 selects the PSRAM).
#   import flash_pmod; flash_pmod.run("doom-full.bin")
#   import flash_pmod; flash_pmod.check()           # IDs only, nothing written
import hashlib
import time
from machine import Pin, SPI
import gf180_board as board

LOADER = "flash_loader.bit"
PIN_RAM_SEL, PIN_QPI_EXIT, PIN_SCK, PIN_MOSI, PIN_MISO, PIN_CS_N = 8, 9, 10, 11, 12, 13
SPI_ID = 1
SPI_HZ = 2_000_000                # SCK out + data back through the fabric: ~85 ns of wires (model) + pads
PAGE, SECTOR = 256, 4096
JEDEC_MFR, JEDEC_TYPES, JEDEC_CAP = 0xEF, (0x40, 0x70), 0x18    # W25Q128JV -IQ / -IM
PSRAM_ID = b"\x0d\x5d"            # APS6404L: MF ID, KGD (known good die)
ADDR_BYTES = 3
ERASED = 0xFF
CMD_WREN, CMD_RDSR1, CMD_RDSR2, CMD_WRSR2 = 0x06, 0x05, 0x35, 0x31
CMD_READ, CMD_PP, CMD_ERASE, CMD_JEDEC = 0x03, 0x02, 0x20, 0x9F
CMD_RST_EN, CMD_RST = 0x66, 0x99
CMD_RDP = 0xAB                    # flash: release power-down
QPI_EXIT_ROM, QPI_EXIT_RAM = b"\xff", b"\xf5"   # QPI framing: 2 SCK each
CONT_RESET = b"\xff" * 4         # flash continuous read (EBh, M = Ax): 6 address + 2 mode SCK, mode FFh ends it
QUAD_NIB = {0xF: 1, 0x5: 0}       # qpi_exit high: SD3 = SD1 = MOSI, SD2 = SD0 = 1 -> MOSI per nibble
SR1_WIP, SR1_BP, SR2_QE = 0x01, 0x1C, 0x02
TIMEOUT_MS = 1000                 # sector erase: 400 ms max
RST_US = 100                      # tRST 30 us
RDP_US = 10                       # tRES1 3 us
REPORT = 64                       # sectors per progress line


class Flash:
    def __init__(self):
        self.cs = Pin(PIN_CS_N, Pin.OUT, value=1)
        self.ram = Pin(PIN_RAM_SEL, Pin.OUT, value=0)
        self.exit = Pin(PIN_QPI_EXIT, Pin.OUT, value=0)
        self.spi_on()

    def spi_on(self):
        self.spi = SPI(SPI_ID, baudrate=SPI_HZ, polarity=0, phase=0, sck=Pin(PIN_SCK), mosi=Pin(PIN_MOSI),
                       miso=Pin(PIN_MISO))

    def quad(self, data):
        """one CS-low frame in QPI framing, exactly 2 SCK per byte (bit-banged: a chip may drop a command with extra
        clocks). Nibbles Fh / 5h only (loader: SD3 = SD1 = MOSI, SD2 = SD0 = 1 while qpi_exit is high)."""
        bits = [QUAD_NIB[n] for b in data for n in (b >> 4, b & 0xF)]
        sck = Pin(PIN_SCK, Pin.OUT, value=0)
        mosi = Pin(PIN_MOSI, Pin.OUT, value=1)
        self.exit.value(1)
        self.cs.value(0)
        for b in bits:
            mosi.value(b)
            sck.value(1)
            sck.value(0)
        self.cs.value(1)
        self.exit.value(0)
        self.spi_on()

    def cmd(self, head, data=None, into=None):
        self.cs.value(0)
        self.spi.write(bytes(head))
        if data is not None:
            self.spi.write(data)
        if into is not None:
            self.spi.readinto(into)
        self.cs.value(1)
        return into

    def reg(self, c):
        return self.cmd((c,), into=bytearray(1))[0]

    def reset(self):
        """flash back to SPI mode whatever a Doom run (QPI) or a load left: continuous read off (mode bits FFh), QPI
        exit FFh in exactly 2 SCK (8 SCK of FFh may not count), release power-down, then the software reset. Each step
        is a no-op for a flash already past it (a partial SPI byte is ignored)."""
        self.quad(CONT_RESET)
        self.quad(QPI_EXIT_ROM)
        self.cmd((CMD_RDP,))
        time.sleep_us(RDP_US)
        self.cmd((CMD_RST_EN,))
        self.cmd((CMD_RST,))
        time.sleep_us(RST_US)

    def wait(self):
        t0 = time.ticks_ms()
        while self.reg(CMD_RDSR1) & SR1_WIP:
            if time.ticks_diff(time.ticks_ms(), t0) > TIMEOUT_MS:
                raise RuntimeError("flash stays busy")

    def flash_id(self):
        j = self.cmd((CMD_JEDEC,), into=bytearray(3))
        ok = j[0] == JEDEC_MFR and j[1] in JEDEC_TYPES and j[2] == JEDEC_CAP
        print("flash JEDEC ID %02X %02X %02X: %s" % (j[0], j[1], j[2], "PASS" if ok else "FAIL (want EF 40/70 18)"))
        return ok

    def psram_id(self):
        """APS6404L read ID in SPI mode, CS moved to the PSRAM (GP8) and back. First QPI exit F5h (a Doom run leaves
        QPI; F5h exists in QPI framing only, 2 SCK: a partial byte for a PSRAM in SPI mode), then the reset."""
        self.ram.value(1)
        self.quad(QPI_EXIT_RAM)
        self.cmd((CMD_RST_EN,))
        self.cmd((CMD_RST,))
        time.sleep_us(RST_US)
        j = self.cmd((CMD_JEDEC,) + (0,) * ADDR_BYTES, into=bytearray(len(PSRAM_ID)))
        self.ram.value(0)
        ok = j == PSRAM_ID
        print("PSRAM ID %02X %02X: %s" % (j[0], j[1], "PASS" if ok else
              "FAIL (want 0D 5D; bridge U1.3-U1.13 / ram_sel?)"))
        return ok

    def ident(self):
        """PASS / FAIL per chip; returns (flash ok, PSRAM ok)."""
        f = self.flash_id()
        return f, self.psram_id()

    def check_id(self):
        f, _ = self.ident()
        if not f:
            raise RuntimeError("not a W25Q128JV (EF 40/70 18): Pmod in J3? CS bridges set? loader configured?")

    def set_qe(self):
        """quad enable (non-volatile): the Doom SoC switches the flash to QPI, which needs it (-IM parts ship with 0)."""
        sr2 = self.reg(CMD_RDSR2)
        if not sr2 & SR2_QE:
            self.cmd((CMD_WREN,))
            self.cmd((CMD_WRSR2, sr2 | SR2_QE))
            self.wait()
            if not self.reg(CMD_RDSR2) & SR2_QE:
                raise RuntimeError("quad enable bit does not stick")
            print("quad enable bit set")

    def read(self, addr, buf):
        return self.cmd((CMD_READ, addr >> 16, addr >> 8 & 0xFF, addr & 0xFF), into=buf)

    def write_sector(self, addr, buf):
        self.cmd((CMD_WREN,))
        self.cmd((CMD_ERASE, addr >> 16, addr >> 8 & 0xFF, addr & 0xFF))
        self.wait()
        for i in range(0, SECTOR, PAGE):
            a = addr + i
            self.cmd((CMD_WREN,))
            self.cmd((CMD_PP, a >> 16, a >> 8 & 0xFF, a & 0xFF), data=buf[i:i + PAGE])
            self.wait()


def fill(f, mv):
    """read until the buffer is full or the file ends (a mounted file may return less)."""
    n = 0
    while n < len(mv):
        k = f.readinto(mv[n:])
        if not k:
            break
        n += k
    return n


def start(loader):
    board.load(loader, {PIN_RAM_SEL: 0, PIN_QPI_EXIT: 0, PIN_SCK: 0, PIN_MOSI: 0, PIN_CS_N: 1})
    fl = Flash()
    fl.reset()
    return fl


def check(loader=LOADER):
    """load the loader, print PASS / FAIL for the flash and the PSRAM; writes nothing."""
    f, p = start(loader).ident()
    ok = f and p
    print("PMOD ID %s" % ("PASS" if ok else "FAIL"))
    return ok


def run(image, loader=LOADER):
    fl = start(loader)
    fl.check_id()
    if fl.reg(CMD_RDSR1) & SR1_BP:
        raise RuntimeError("flash is write protected (status register 1 BP bits)")
    fl.set_qe()
    new, old = bytearray(SECTOR), bytearray(SECTOR)
    mv = memoryview(new)
    want = hashlib.sha256()
    size = written = sector = 0
    t0 = time.ticks_ms()
    with open(image, "rb") as f:
        while True:
            n = fill(f, mv)
            if not n:
                break
            want.update(mv[:n])
            size += n
            for i in range(n, SECTOR):
                new[i] = ERASED
            addr = sector * SECTOR
            if fl.read(addr, old) != new:
                fl.write_sector(addr, mv)
                written += 1
                if fl.read(addr, old) != new:
                    raise RuntimeError("verify failed in the sector at 0x%06X" % addr)
            sector += 1
            if sector % REPORT == 0:
                print("%d KB, %d sectors written" % (size // 1024, written))
    got = hashlib.sha256()
    mo = memoryview(old)
    for i in range(0, size, SECTOR):
        fl.read(i, old)
        got.update(mo[:min(SECTOR, size - i)])
    g, w = got.digest(), want.digest()
    ok = g == w
    print("%s: %d bytes, %d of %d sectors written, %d s, sha256 %s" % (
        "FLASH OK" if ok else "FLASH BAD", size, written, sector, time.ticks_diff(time.ticks_ms(), t0) // 1000,
        "".join("%02x" % b for b in g[:4])))
    return ok
