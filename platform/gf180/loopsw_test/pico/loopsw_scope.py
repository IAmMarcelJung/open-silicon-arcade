# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# loopsw_scope (MicroPython on the board RP2040): hold the X4Y12 loop for an oscilloscope (README.md "Scope packages").
# Loads a loopsw bitstream, writes one content set (loopsw_sets.py) or keeps the power-up contents, turns the probe pads
# on and leaves the design running. Probe A = BD0 ^ inject on fpga[44] (GP11) and, in the scope packages, on J5 pin 1
# (fpga[27]); probe B = (psel ? BD3 : BD1) ^ inject on fpga[42] (GP13) and J5 pin 2 (fpga[25]); J5 pin 5 = GND.
# inject (GP12) is held low.
#   import loopsw_scope as sc
#   sc.show("ring_b0")                    # loopsw_scope.bit, set ring_b0, psel 0, fabric clock 3.125 MHz
#   sc.show("gray4", bit=sc.BIT_REG)      # registered loop: one step per fabric clock
#   sc.show(None)                         # power-up contents
#   sc.clock(20)                          # fabric clock 125 MHz / 20 while holding (registered loop: steps follow it)
#   sc.freeze()                           # fabric clock stopped (GP0 low): the registered loop holds its state
#   sc.stop()                             # reset low, probe pads off (high-Z)
# Needs on the Pico: loopsw_run.py and what it needs, bitstreams/loopsw_scope.bit / loopsw_scope_reg.bit.
from machine import Pin
import loopsw_run as R
import loopsw_sets as ls
import gf180_board as board

BIT = "bitstreams/loopsw_scope.bit"
BIT_REG = "bitstreams/loopsw_scope_reg.bit"
HOLD = {R.PIN_TX: 1, R.PIN_RST: 0, R.PIN_INJECT: 0}
CLK_LOW = 0


def show(name, psel=0, bit=BIT, div=R.SAFE_DIV):
    """load bit, write set `name` (None: keep the power-up contents), probes on, hold -> True if all acknowledged"""
    board.load(bit, HOLD)
    link = R.Link(R.SYS_DEFAULT, div)
    ok = True
    if name is None:
        fr = link.frames(1, True)
        ok = bool(fr)
        print("power-up contents %s" % (R.words_hex(fr[0]["ram"]) if fr else "NO FRAMES"))
    else:
        _, g, dec, what = ls.get(name)
        ok, _ = link.write(ls.words(g, dec))
        print("set %s (%s): write %s" % (name, what, "ok" if ok else "FAIL"))
    print("edges/s: %s" % R.show_probes(R.probes(link)))
    on = link.cfg(1, psel)
    print("HOLDING %s at %.3f MHz fabric clock, probes %s: A = BD0, B = %s" % (
        bit, link.f / R.MHZ, "on" if on else "NOT ACKNOWLEDGED", R.PROBE_BITS[psel][1]))
    return ok and on


def clock(div):
    """change the fabric clock while holding (the UART is not used again until stop())"""
    f = R.set_clock(R.SYS_DEFAULT, div)
    print("fabric clock %.3f MHz" % (f / R.MHZ))
    return f


def freeze():
    """stop the fabric clock (GP0 low); clock(div) starts it again"""
    Pin(board.PIN_CLK, Pin.OUT, value=CLK_LOW)
    print("fabric clock stopped")


def stop():
    link = R.Link(R.SYS_DEFAULT, R.SAFE_DIV)
    link.cfg(0, 0)
    link.close()
    print("stopped: reset low, probe pads high-Z")
