# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# doom_start (MicroPython on the board RP2040): load the Doom SoC bitstream with the CPU held in reset, set the fabric
# clock, start. The image must be in the Pmod flash (flash_pmod.py).
#   import doom_start; doom_start.run()            # bitstreams/doom_dec.bit, 125 MHz / 24 = 5.21 MHz
#   doom_start.run(div=25)                         # 125 MHz / 25 = 5.00 MHz: a die that fails 125/24
#   doom_start.run("bitstreams/other.bit", divs=(24,))   # a package not in CLK_DIVS: its SOURCE.txt's divisors
import time
from machine import Pin
import gf180_board as board

PIN_CPU_RST_N = 10                # fpga[45]
SYS_CLK = 125_000_000
# allowed divisors per bitstream file name, first = default; odd = duty 50 % +- half a SYS_CLK period,
# PSRAM refresh needs >= 5.0 MHz (DIV_MAX)
CLK_DIVS = {"doom_dec.bit": (24, 25),        # doom_dec-1dee29ee: chip 1 passes 125/24, a second die only 125/25
            "doom_dec_tied.bit": (24, 25)}   # doom_dec_tied-3a6762a3: same placement and routing
DIV_MIN = 2                       # PWM: one count high, one low
DIV_MAX = 25
RST_MS = 10


def run(bitstream="bitstreams/doom_dec.bit", div=None, divs=None):
    divs = divs or CLK_DIVS.get(bitstream.split("/")[-1])
    if not divs:
        raise ValueError("no divisors known for %s: pass divs= (its package SOURCE.txt)" % bitstream)
    if any(not isinstance(d, int) or d < DIV_MIN or d > DIV_MAX for d in divs):
        raise ValueError("divisors must be integers in %d..%d (PSRAM floor)" % (DIV_MIN, DIV_MAX))
    div = divs[0] if div is None else div
    if div not in divs:
        raise ValueError("div must be one of %s" % (divs,))
    f = board.load(bitstream, {PIN_CPU_RST_N: 0}, SYS_CLK // div)
    time.sleep_ms(RST_MS)
    Pin(PIN_CPU_RST_N, Pin.OUT, value=1)
    print("Doom started, fabric clock %.3f MHz" % (f / 1e6))


def stop():
    Pin(PIN_CPU_RST_N, Pin.OUT, value=0)
