# SPDX-License-Identifier: Apache-2.0
# code.py — PAD_UART bridge (CircuitPython, Raspberry Pi Pico / Pico 2): USB SNES-style pad on a PIO-USB
# host port (GP16 D+, GP17 D-) -> 4-byte packets on UART0 TX (GP0) -> Greyhound SER_RX. Protocol:
# common/PAD_UART.md. Debug lines go to the Pico's own USB serial console.
import array
import time

import board
import busio
import usb.core
import usb_host

BAUD = 115200
KEEPALIVE_S = 0.05          # 20 Hz
# Low-speed pad, bInterval 10 ms: a read returns after ~10 ms, so 10 ms timed out ~40 % of reads (measured).
POLL_TIMEOUT_MS = 20
SYNC = 0xA5
CRC_POLY = 0x07
BYTE = 0xFF
HI_SHIFT = 8
RESCAN_S = 1.0
LEARN = False               # True: print every raw report that changes (to map an unknown pad)

# SNES mask bits (PAD_UART.md): 1 = pressed.
B, Y, SELECT, START, UP, DOWN, LEFT, RIGHT, A, X, L, R = (1 << i for i in range(12))

AXIS_LOW = 0x40             # axis byte below = left/up
AXIS_HIGH = 0xC0            # above = right/down

# Per VID:PID: endpoint, axes (byte index x, y) and buttons (mask bit, byte index, bit mask).
# DragonRise 0079:0011 = the common generic USB SNES pad (layout from public reports: VERIFY with LEARN).
DRAGONRISE = {
    "ep": 0x81,
    "len": 8,               # = wMaxPacketSize: a larger buffer waits for more data and times out every read
    "x": 3, "y": 4,
    "buttons": ((X, 5, 0x10), (A, 5, 0x20), (B, 5, 0x40), (Y, 5, 0x80),
                (L, 6, 0x01), (R, 6, 0x02), (SELECT, 6, 0x10), (START, 6, 0x20)),
}
# 081f:e401 "USB gamepad" (lsusb: Manta), the tested pad: 8 B report, X / Y in bytes 0 / 1 (bytes 3 / 4 sit at
# 0x80), buttons 1-4 = byte 5 bits 4-7, 5-10 = byte 6 bits 0-5. Idle 7f 7f 00 80 80 0f 00 00, A + Left
# 00 7f 00 80 80 2f 00 00 (measured). Names per number as DragonRise (1 X, 2 A, 3 B, 4 Y, 5 L, 6 R,
# 9 Select, 10 Start); A checked on the pad, the rest: VERIFY with LEARN.
MANTA = dict(DRAGONRISE, x=0, y=1)
PADS = {
    (0x0079, 0x0011): DRAGONRISE,
    (0x081F, 0xE401): MANTA,
}
FALLBACK = DRAGONRISE       # unknown pad: most clones use this layout; run with LEARN = True if it is wrong


def crc8(data):
    c = 0
    for b in data:
        c ^= b
        for _ in range(8):
            c = ((c << 1) ^ CRC_POLY) & BYTE if c & 0x80 else (c << 1) & BYTE
    return c


def packet(mask):
    lo, hi = mask & BYTE, (mask >> HI_SHIFT) & BYTE
    return bytes((SYNC, lo, hi, crc8((lo, hi))))


def decode(layout, rep, n):
    m = 0
    x, y = layout["x"], layout["y"]
    if x < n:
        m |= LEFT if rep[x] < AXIS_LOW else RIGHT if rep[x] > AXIS_HIGH else 0
    if y < n:
        m |= UP if rep[y] < AXIS_LOW else DOWN if rep[y] > AXIS_HIGH else 0
    for bit, idx, bm in layout["buttons"]:
        if idx < n and rep[idx] & bm:
            m |= bit
    return m


def open_pad():
    for dev in usb.core.find(find_all=True):
        key = (dev.idVendor, dev.idProduct)
        layout = PADS.get(key, FALLBACK)
        print("pad %04x:%04x %s" % (key[0], key[1], "known" if key in PADS else "UNKNOWN -> fallback layout"))
        try:
            dev.set_configuration()
        except usb.core.USBError:
            pass
        return dev, layout
    return None, None


def main():
    uart = busio.UART(board.GP0, None, baudrate=BAUD)   # TX idles high from here on
    usb_host.Port(board.GP16, board.GP17)
    rep = None
    dev, layout = None, None
    mask, last_sent, last_scan, last_rep = 0, 0.0, 0.0, None
    while True:
        now = time.monotonic()
        if dev is None and now - last_scan > RESCAN_S:
            last_scan = now
            dev, layout = open_pad()
            if dev is not None:
                rep = array.array("B", [0] * layout["len"])
        new = mask
        if dev is not None:
            try:
                n = dev.read(layout["ep"], rep, timeout=POLL_TIMEOUT_MS)
                new = decode(layout, rep, n)
                if LEARN and bytes(rep[:n]) != last_rep:
                    last_rep = bytes(rep[:n])
                    print("report", " ".join("%02x" % b for b in last_rep))
            except usb.core.USBTimeoutError:
                pass
            except usb.core.USBError:
                print("pad lost")
                dev, new = None, 0
        if new != mask or now - last_sent >= KEEPALIVE_S:
            if new != mask:
                print("mask %04x" % new)
            mask = new
            uart.write(packet(mask))
            last_sent = now


main()
