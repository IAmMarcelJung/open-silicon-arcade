#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""pad_sniff.py PORT: laptop-side check of the bridge's UART output (USB-serial adapter RX <- bridge GP0).
Decodes PAD_UART packets (common/PAD_UART.md) and prints the pressed buttons on every change + packet rate."""
import sys
import time

import serial  # pyserial

BAUD = 115200
SYNC = 0xA5
NAMES = ("B", "Y", "SELECT", "START", "UP", "DOWN", "LEFT", "RIGHT", "A", "X", "L", "R")
RATE_S = 5.0


def crc8(data):
    c = 0
    for b in data:
        c ^= b
        for _ in range(8):
            c = ((c << 1) ^ 0x07) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


def main():
    port = serial.Serial(sys.argv[1], BAUD, timeout=0.2)
    buf, mask, ok, bad, t0 = bytearray(), None, 0, 0, time.monotonic()
    while True:
        buf += port.read(64)
        while len(buf) >= 4:
            if buf[0] != SYNC or buf[2] & 0xF0 or crc8(buf[1:3]) != buf[3]:
                del buf[0]
                bad += 1
                continue
            m = buf[1] | buf[2] << 8
            del buf[:4]
            ok += 1
            if m != mask:
                mask = m
                print("%04x %s" % (m, " ".join(n for i, n in enumerate(NAMES) if m >> i & 1) or "-"))
        if time.monotonic() - t0 > RATE_S:
            print("[%.1f packets/s, %d bad bytes]" % (ok / RATE_S, bad))
            ok, bad, t0 = 0, 0, time.monotonic()


if __name__ == "__main__":
    main()
