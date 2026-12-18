#!/usr/bin/env python3
"""pad_stream.py gen OUT | check LOG: PAD_UART test stream for rvsim -u and its log checker.
Stream: junk, one packet per button, a bad-CRC packet (must never show), a misframed SYNC (mask 0x00A5 must
still arrive), R (pad_test stops polling -> overrun), packets after it (recovery), then silence -> timeout."""
import sys

SYNC = 0xA5
POLY = 0x07
BUTTONS = 12
BAD_MASK = 0x0FFF          # sent with a wrong CRC only
MISFRAME_MASK = 0x00A5     # mask_lo == SYNC
PAUSE_MASK = 1 << 11       # R: pad_test pauses polling
AFTER = [0x0101 + i for i in range(40)]   # keep the line busy through the pause


def crc8(data):
    c = 0
    for b in data:
        c ^= b
        for _ in range(8):
            c = ((c << 1) ^ POLY) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


def pkt(m, good=True):
    lo, hi = m & 0xFF, m >> 8
    c = crc8([lo, hi])
    return bytes([SYNC, lo, hi, c if good else c ^ 1])


def gen(out):
    s = bytes([0x00, 0xFF, 0x13, SYNC, 0x37])                 # junk incl. a lone SYNC
    s += b"".join(pkt(1 << i) for i in range(BUTTONS - 1))
    s += pkt(BAD_MASK, good=False)
    s += bytes([0x42]) + pkt(MISFRAME_MASK)
    s += pkt(0) + pkt(PAUSE_MASK) + b"".join(pkt(m) for m in AFTER)
    open(out, "wb").write(s)


def check(log):
    sent = {1 << i for i in range(BUTTONS)} | {MISFRAME_MASK, 0} | set(AFTER)
    seen, tos, stats, errs = [], 0, None, []
    for ln in open(log, errors="replace"):
        f = ln.split()
        if f[:1] == ["M"]:
            seen.append(int(f[1], 16))
        elif f[:1] == ["T"]:
            tos += 1
        elif f[:1] == ["S"]:
            stats = [int(x) for x in f[1:]]
    if any(m not in sent for m in seen):
        errs.append("unsent mask accepted: %s" % [hex(m) for m in seen if m not in sent])
    for need in (1, MISFRAME_MASK, PAUSE_MASK):
        if need not in seen:
            errs.append("missing mask %#x" % need)
    if PAUSE_MASK in seen and not any(m in AFTER for m in seen[seen.index(PAUSE_MASK) + 1:]):
        errs.append("no recovery after the pause")
    if not tos or not stats:
        errs.append("no timeout after the stream")
    elif stats[2] == 0:
        errs.append("pause caused no overrun (test too weak)")
    print("masks %d, timeouts %d, stats ok/bad/or/to %s" % (len(seen), tos, stats))
    print("\n".join(errs) or "PASS")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(gen(sys.argv[2]) if sys.argv[1] == "gen" else check(sys.argv[2]))
