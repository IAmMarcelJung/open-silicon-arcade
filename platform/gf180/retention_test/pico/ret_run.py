# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# ret_run (MicroPython on the board RP2040): RegFile / GF_SRAM retention across reconfiguration (README.md).
# One call runs every scenario; each writes a fresh seed with retention.bit, does something, reads back:
#   control   read again, idle DWELL_MS with the clock running, rst_n pulse (the write gate)
#   reload    reload retention.bit
#   blank     blank.bit (empty config, pads high-Z) for DWELL_MS, then retention.bit
#   <name>    every FOREIGN design for DWELL_MS, then retention.bit
#   stop<N>   fabric clock stopped N s
# Per scenario: words changed per memory (RegFile nibbles, SRAM bytes), bits 0 -> 1 / 1 -> 0; on a change the full
# image ("img <scenario> <seed> <hex>") for tools/ret_read.py. The first read after the first load ("powerup") shows
# what the chip held before.
# Needs on the Pico: ret_map.py, ret_decode.py, gf180_board.py, bitstreams/{retention,blank}.bit + the FOREIGN files.
#   import ret_run; ret_run.run()
import time
import binascii
import machine
from machine import Pin, UART
import ret_map as rm
import ret_decode as rd
import gf180_board as board

BIT = "bitstreams/retention.bit"
BLANK = "bitstreams/blank.bit"
PIN_TX = 8             # UART1 TX -> fpga[47] = rx
PIN_UART_RX = 9        # UART1 RX <- fpga[46] = uart_tx
PIN_RST = 10           # -> fpga[45] = rst_n (low = reset; also blocks every write)
# other designs loaded between write and read: (name, file, pins held during and after their load). GP8 high in all:
# retention.bit's rx idle while it is being overwritten (skew2 releases its rst_n = GP10, retention.bit's too)
FOREIGN = (("skew2", "bitstreams/skew2.bit", {PIN_TX: 1, PIN_RST: 1}),
           ("lcd_test", "bitstreams/lcd_test.bit", {PIN_TX: 1, 10: 0, 11: 0, 12: 0, 13: 1}))
HOLD_RET = {PIN_TX: 1, PIN_RST: 0}
UART_ID = 1
UART_RXBUF = 8192
F_RUN = 3_125_000      # 125 MHz / 40: nextpnr Fmax 7.74 MHz (tt3v30)
DWELL_MS = 1000
STOP_S = (1, 10)
RST_MS = 10
FRAME_MS = 1000        # timeout per frame (one frame takes ~0.1 s at F_RUN)
POLL_MS = 2
SEED0 = 0x11           # seeds SEED0, SEED0 + SEED_STEP, ...
SEED_STEP = 0x22
MHZ = 1e6
HEX_CHUNK = 64


class Link:
    """retention.bit running at F_RUN: reset released, UART at clk / BAUD_DIV"""

    def __init__(self):
        self.rst = Pin(PIN_RST, Pin.OUT, value=0)
        self.f = board.set_clock(F_RUN)
        self.uart = UART(UART_ID, baudrate=self.f // rm.BAUD_DIV, tx=Pin(PIN_TX), rx=Pin(PIN_UART_RX),
                         rxbuf=UART_RXBUF)
        time.sleep_ms(RST_MS)
        while self.uart.any():
            self.uart.read()
        self.p = rd.Parser()
        self.crc = self.junk = 0
        self.rst.value(1)
        time.sleep_ms(RST_MS)

    def frame(self, cmd):
        """send cmd, return the next frame (None on timeout)"""
        self.uart.write(bytes(cmd))
        t0 = time.ticks_ms()
        while time.ticks_diff(time.ticks_ms(), t0) < FRAME_MS:
            data = self.uart.read()
            if not data:
                time.sleep_ms(POLL_MS)
                continue
            for kind, v in self.p.feed(data):
                if kind == "frame":
                    return v
                if kind == "crc":
                    self.crc += 1
                else:
                    self.junk += v
        return None

    def read(self):
        return self.frame((rm.CMD_R, rm.R_KEY))

    def write(self, seed):
        return self.frame((rm.CMD_W, seed, ~seed & rm.BYTE_MASK))


def print_img(name, seed, b):
    """one line "img <name> <seed> <hex>", printed in pieces (no 6.5 kB string on the Pico heap)"""
    print("img %s %02x " % (name, seed), end="")
    mv = memoryview(b)
    for i in range(0, len(b), HEX_CHUNK):
        print(binascii.hexlify(mv[i:i + HEX_CHUNK]).decode(), end="")
    print()


def load(path, hold):
    board.load(path, hold)


def report(name, seed, exp, fr, link):
    """one line per scenario (+ the image if anything changed); returns the number of changed words"""
    if fr is None:
        print("scen %s seed %02x: NO FRAME (crc %d junk %d)" % (name, seed, link.crc, link.junk))
        return -1
    res = rd.compare(exp, fr["data"])
    n = sum(w for _, w, _, _ in res)
    up = sum(x for _, _, x, _ in res)
    down = sum(x for _, _, _, x in res)
    print("scen %s seed %02x: %s, %d words changed (bits 0->1 %d, 1->0 %d); wcnt %d seq %d crc %d junk %d" % (
        name, seed, "UNCHANGED" if n == 0 else "CHANGED", n, up, down, fr["wcnt"], fr["seq"], link.crc, link.junk))
    print("  per memory: " + " ".join("%s %d" % (t, w) for t, w, _, _ in res))
    if n:
        print_img(name, seed, fr["data"])
    return n


def write(link, name, seed):
    """write seed, check the frame that follows; returns the image (None if the write did not read back)"""
    exp = rm.pattern(seed)
    fr = link.write(seed)
    ok = fr is not None and fr["after_wr"] and fr["seed"] == seed and fr["data"] == exp
    print("write %s seed %02x: %s" % (name, seed, "ok" if ok else "FAIL" if fr else "NO FRAME"))
    if fr is not None and not ok:
        report(name + "_write", seed, exp, fr, link)
    return exp if ok else None


def stop_clock():
    machine.PWM(Pin(board.PIN_CLK)).deinit()
    Pin(board.PIN_CLK, Pin.OUT, value=0)


def run(foreign=FOREIGN, dwell_ms=DWELL_MS, stops=STOP_S, blank=BLANK):
    seed = SEED0
    load(BIT, HOLD_RET)
    try:
        link = Link()
        fr = link.read()
        if fr is None:
            print("NO FRAMES at %.3f MHz (config / clock / reset / UART pin)" % (link.f / MHZ))
            return
        print("powerup: wcnt %d seq %d" % (fr["wcnt"], fr["seq"]))
        print_img("powerup", 0, fr["data"])

        # control: no reconfiguration
        exp = write(link, "control", seed)
        if exp is None:
            return
        report("control_read", seed, exp, link.read(), link)
        time.sleep_ms(dwell_ms)
        report("control_idle", seed, exp, link.read(), link)
        link.rst.value(0)
        time.sleep_ms(RST_MS)
        link.rst.value(1)
        time.sleep_ms(RST_MS)
        report("control_rst", seed, exp, link.read(), link)

        steps = [("reload", None, None)]
        if blank:
            steps.append(("blank", blank, HOLD_RET))
        steps += [(n, p, h) for n, p, h in foreign]
        steps += [("stop%d" % s, s, None) for s in stops]
        for name, what, hold in steps:
            seed = (seed + SEED_STEP) & rm.BYTE_MASK
            link = Link()
            exp = write(link, name, seed)
            if exp is None:
                continue
            if name.startswith("stop"):
                stop_clock()
                time.sleep(what)
            else:
                if what is not None:
                    load(what, hold)
                    board.set_clock(F_RUN)
                    time.sleep_ms(dwell_ms)
                load(BIT, HOLD_RET)
            link = Link()
            report(name, seed, exp, link.read(), link)
    finally:
        Pin(PIN_RST, Pin.OUT, value=0)
    print("done")
