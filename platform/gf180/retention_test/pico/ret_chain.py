# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# ret_chain (MicroPython on the board RP2040): load chains (README.md "tie-off and load chains"). Per chain:
# retention.bit writes a seed, the listed bitstreams are loaded one after the other (each running `dwell` ms at
# ret_run.F_RUN), retention.bit reads back; output lines as ret_run (tools/ret_read.py reads them).
# Needs ret_run's files + bitstreams/{lcd_test,blank,lcd_test_tied,blank_tied}.bit (tieoff-* package).
#   import ret_chain; ret_chain.run()
import time
import ret_run as r

T, B = "bitstreams/lcd_test_tied.bit", "bitstreams/blank_tied.bit"
L, U = "bitstreams/lcd_test.bit", "bitstreams/blank.bit"
HOLD = r.FOREIGN[1][2]          # lcd_test's pins; blank leaves every pad high-Z
LONG_MS = 10_000
# (name, seed, bitstreams loaded in between, dwell ms)
CHAINS = (("t1", 0x13, (T,), r.DWELL_MS),
          ("t5", 0x35, (T, B, T, B, T), r.DWELL_MS),
          ("u1", 0x57, (L,), r.DWELL_MS),
          ("u5", 0x79, (L, U, L, U, L), r.DWELL_MS),
          ("t1_dwell0", 0x9B, (T,), 0),
          ("t1_dwell10s", 0xBD, (T,), LONG_MS))


def chain(name, seed, files, dwell):
    r.load(r.BIT, r.HOLD_RET)
    link = r.Link()
    exp = r.write(link, name, seed)
    if exp is None:
        return
    for f in files:
        r.load(f, HOLD)
        r.board.set_clock(r.F_RUN)
        time.sleep_ms(dwell)
    r.load(r.BIT, r.HOLD_RET)
    link = r.Link()
    r.report(name, seed, exp, link.read(), link)


def run(chains=CHAINS):
    try:
        for c in chains:
            chain(*c)
    finally:
        r.Pin(r.PIN_RST, r.Pin.OUT, value=0)
    print("done")
