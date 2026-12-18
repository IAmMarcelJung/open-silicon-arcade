# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# pr_run (MicroPython on the board RP2040): partial reconfiguration test. Full load of pr_a.bit, design running, then
# partial packets (one CS-low transfer each) into the running design; after each: LUT bits switched as expected, keeper
# counters never restarted, design ran during the load (busy counter), packet count. Needs on the Pico: pr_decode.py,
# platform/gf180/pico/gf180_board.py; bitstreams/pr_a.bit + bitstreams/pr_*.bin (package pr_b-*).
#   import pr_run; pr_run.run()
import time
import machine
from machine import Pin, UART
import pr_decode as pd
import gf180_board as board

DIR = "bitstreams/"
FULL = "pr_a.bit"
PIN_UART_TX = 8        # UART1 TX -> fpga[47] (high-Z in pr_test, unused)
PIN_UART_RX = 9        # UART1 RX <- fpga[46] = pr_test uart_tx
PIN_RST = 10           # -> fpga[45] = pr_test rst_n (low = reset)
UART_ID = 1
BAUD_DIV = 16          # pr_test BAUD_DIV
UART_RXBUF = 8192
SYS_CLK = 125_000_000
RUN_DIV = 32           # 125 MHz / 32 = 3.91 MHz (even: 50 % duty; nextpnr 6.59 MHz)
RST_MS = 10
WIN_MS = 500           # frames read before / after each load
MIN_FRAMES = 50
HDR_WORDS = 5          # packet words before busy rises (prefix incl. sync)
WORD_BITS = 32
BCNT_TOL = 0.25        # measured busy clocks vs words x 32 x clk / baud (SPI baud rounding, busy_wait latency)
SEQ_TOL = 0.25         # frame gap vs wall time across a load
SEQ_SLACK = 20         # frames
MS = 1000
# packet: (LUT bits it writes, LUT variant written: 1 = B); LUT bits per column = pr_decode.COL_LUTS
PKT = {
    "pr_c3_b.bin": (pd.COL_LUTS[3], 1),
    "pr_a2b.bin": (pd.ALL_LUTS, 1),
    "pr_b2a.bin": (pd.ALL_LUTS, 0),
    "pr_empty.bin": (0, 0),
}
# steps: packets sent back to back (one transfer each), then check
STEPS = (
    ("pr_c3_b.bin",),
    ("pr_a2b.bin",),
    ("pr_b2a.bin",),
    ("pr_empty.bin",),
    ("pr_c3_b.bin", "pr_a2b.bin", "pr_b2a.bin"),
    ("pr_c3_b.bin",),
)


def read_frames(uart, ms):
    """frames received for `ms` (0 = what is buffered now) -> (frames, junk bytes, end ticks)."""
    p = pd.Parser()
    frames, junk = [], 0
    t0 = time.ticks_ms()
    while True:
        data = uart.read()
        if data:
            for e in p.feed(data):
                if e[0] == "frame":
                    frames.append(e[1])
                else:
                    junk += e[1]
        if time.ticks_diff(time.ticks_ms(), t0) >= ms:
            break
        if not data:
            time.sleep_ms(1)
    return frames, junk, time.ticks_ms()


def stream_errors(frames, mask, min_frames=MIN_FRAMES):
    """keeper relation, consecutive seq, constant LUT mask and packet count inside one window."""
    err = []
    if len(frames) < min_frames:
        err.append("only %d frames" % len(frames))
    for i, f in enumerate(frames):
        if not pd.keeper_ok(f):
            err.append("keeper cyc %08x seq %06x" % (f["cyc"], f["seq"]))
        if pd.b_mask(f) != mask:
            err.append("seq %06x: LUT mask %02x, want %02x" % (f["seq"], pd.b_mask(f), mask))
        if i and (f["seq"] != (frames[i - 1]["seq"] + 1) & pd.SEQ_MASK or f["nload"] != frames[0]["nload"]):
            err.append("seq %06x after %06x, nload %d" % (f["seq"], frames[i - 1]["seq"], f["nload"]))
    return err[:4]


def check_step(prev, frames, old, mask, nload, busy_want, gap_want):
    """frames after a step: leading ones still from before the load (same nload, old mask), then the new state."""
    if not prev:
        return False, "no frames before the load"
    k = 0
    while k < len(frames) and frames[k]["nload"] == prev["nload"]:
        k += 1
    err = stream_errors([prev] + frames[:k], old, 0)
    post = frames[k:]
    if not post:
        return False, "no frame with a new packet count (packet not seen?); " + "; ".join(err)
    err += stream_errors(post, mask, MIN_FRAMES)
    first = post[0]
    last = frames[k - 1] if k else prev
    gap = (first["seq"] - last["seq"]) & pd.SEQ_MASK
    if not (1 <= gap <= gap_want * (1 + SEQ_TOL) + SEQ_SLACK):
        err.append("seq gap %d frames, wall time says <= ~%d (restart?)" % (gap, gap_want))
    dn = (first["nload"] - prev["nload"]) & pd.NLOAD_MASK
    if dn != nload:
        err.append("nload +%d, want +%d" % (dn, nload))
    db = (first["bcnt"] - prev["bcnt"]) & pd.BCNT_MASK
    if abs(db - busy_want) > BCNT_TOL * busy_want + SEQ_SLACK:
        err.append("busy %d clk, want ~%d" % (db, busy_want))
    info = "gap %d frames, busy %d clk (~%d): %s" % (gap, db, busy_want, "; ".join(err[:4]) or "OK")
    return not err, info


def run(clk_div=RUN_DIV, win_ms=WIN_MS):
    f = SYS_CLK // clk_div
    board.load(DIR + FULL, {PIN_RST: 0})
    fa = board.set_clock(f)
    Pin(PIN_UART_RX, Pin.IN, Pin.PULL_UP)       # pads are high-Z during every load: keep the line idle
    uart = UART(UART_ID, baudrate=fa // BAUD_DIV, tx=Pin(PIN_UART_TX), rx=Pin(PIN_UART_RX), rxbuf=UART_RXBUF)
    rst = Pin(PIN_RST, Pin.OUT, value=0)
    time.sleep_ms(RST_MS)
    while uart.any():
        uart.read()
    rst.value(1)
    print("pr_a.bit loaded, design clock %.3f MHz" % (fa / 1e6))
    mask = 0
    frames, junk, _ = read_frames(uart, win_ms)
    err = stream_errors(frames, mask)
    print("start: %d frames, mask %02x, %s" % (len(frames), mask, "; ".join(err) or "OK"))
    fails = len(err) > 0
    for step in STEPS:
        data = []
        for name in step:
            with open(DIR + name, "rb") as fh:
                data.append(fh.read())
        more, _, t_end = read_frames(uart, 0)
        frames += more
        prev = frames[-1] if frames else None
        words, baud = 0, 0
        old = mask
        t0 = time.ticks_ms()
        for name, d in zip(step, data):
            baud = board.load_partial(d, fa)
            words += len(d) // pd.WORD_BYTES - HDR_WORDS
            bits, var = PKT[name]
            mask = (mask & ~bits) | (bits if var else 0)
        t_load = time.ticks_diff(time.ticks_ms(), t0)
        frames, junk, t_after = read_frames(uart, win_ms)
        ok, info = check_step(prev, frames, old, mask, len(step), words * WORD_BITS * fa // baud,
                              time.ticks_diff(t_after - win_ms, t_end) * fa // (MS << pd.FRAME_LOG2))
        fails |= not ok
        print("%s -> mask %02x: %d frames, %d junk B, load %d ms, %s" % ("+".join(step), mask, len(frames), junk,
                                                                        t_load, info))
    print("config flash JEDEC id: %s" % board.jedec())
    board.release()
    time.sleep_ms(RST_MS)
    while uart.any():
        uart.read()
    prev = frames[-1] if frames else None
    with open(DIR + "pr_empty.bin", "rb") as fh:
        board.load_partial(fh.read(), fa)
    frames, junk, _ = read_frames(uart, win_ms)
    err = stream_errors(frames, mask)
    if not prev or not frames or frames[0]["seq"] <= prev["seq"] or frames[0]["nload"] == prev["nload"]:
        err.append("seq went back or no new packet count: design restarted or packet not seen")
    fails |= len(err) > 0
    print("chip reset (JEDEC read) + empty packet -> mask %02x: %d frames: %s" % (mask, len(frames),
                                                                              "; ".join(err) or "OK"))
    print("RESULT: %s" % ("FAIL" if fails else "PASS"))
    return not fails
