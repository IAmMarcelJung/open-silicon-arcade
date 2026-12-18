# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# rf_run (MicroPython on the board RP2040): load an rf_test bitstream, wait for config done, then per fabric clock:
# reset the fabric design, read N UART frames, print per-tile results. Needs on the Pico: rf_decode.py and
# platform/gf180/pico/gf180_board.py; bitstreams in bitstreams/.
#   import rf_run; rf_run.run("bitstreams/rf_a0b0.bit")              # default clock list
#   rf_run.run("bitstreams/rf_dump.bit", freqs=(rf_run.FREQS[1],), wins=2)  # dump: raw contents
import time
import machine
from machine import Pin, UART
import rf_decode as rd
import gf180_board as board

PIN_CLK = 0            # fabric clock (PWM)
PIN_UART_TX = 8        # UART1 TX -> fpga[47] (high-Z in rf_test, unused)
PIN_UART_RX = 9        # UART1 RX <- fpga[46] = rf_test uart_tx
PIN_RST = 10           # cpu_rst_n -> fpga[45] = rf_test rst_n (low = reset)
UART_ID = 1
BAUD_DIV = 16          # rf_test BAUD_DIV: baud = fabric clock / 16
UART_RXBUF = 4096
PWM_DUTY = 32768       # 50 %
RST_MS = 10
# 125 MHz / even N: exact frequency and 50 % duty (odd N is not 50 %): /124 1.01, /24 5.21, /22 5.68, /20 6.25,
# /18 6.94, /16 7.81, /14 8.93, /12 10.42, /10 12.5 MHz
SYS_CLK = 125_000_000
CLK_DIVS = (124, 24, 22, 20, 18, 16, 14, 12, 10)
FREQS = tuple(SYS_CLK // n for n in CLK_DIVS)
WIN_PASSES = 16        # rf_test WIN_LOG2 = 4
PASS_CLKS = 32768      # clk per pass (8 patterns x 16 blocks x 32 addr x 8 clk)
FRAME_BITS = 10
DUMP_BYTES = rd.N_SUM + rd.N_DUMP + 2
WIN_MARGIN = 3         # timeout = margin x (window + frame time)
MS = 1000


def set_clock(f):
    pwm = machine.PWM(Pin(PIN_CLK), freq=f, duty_u16=PWM_DUTY)
    fa = pwm.freq()
    n = round(SYS_CLK / fa)
    if n % 2:
        print("  note: 125 MHz / %d is odd -> duty not 50 %% (%d/%d high)" % (n, n // 2, n))
    return fa


def window_ms(f):
    clks = WIN_PASSES * PASS_CLKS + DUMP_BYTES * FRAME_BITS * BAUD_DIV
    return WIN_MARGIN * clks * MS // f + 1


def measure(f, wins):
    """reset the design at clock f, collect `wins` summaries (+ dumps) -> (summaries, dumps, junk bytes)."""
    rst = Pin(PIN_RST, Pin.OUT, value=0)
    fa = set_clock(f)
    uart = UART(UART_ID, baudrate=fa // BAUD_DIV, tx=Pin(PIN_UART_TX), rx=Pin(PIN_UART_RX), rxbuf=UART_RXBUF)
    time.sleep_ms(RST_MS)
    while uart.any():
        uart.read()
    rst.value(1)
    p = rd.Parser()
    sums, dumps, junk = [], [], 0
    t0 = time.ticks_ms()
    limit = wins * window_ms(fa)
    while len(sums) < wins or (sums and sums[-1]["dump"] and len(dumps) < len(sums)):
        if time.ticks_diff(time.ticks_ms(), t0) > limit:
            break
        data = uart.read()
        if not data:
            time.sleep_ms(1)
            continue
        for e in p.feed(data):
            if e[0] == "sum":
                sums.append(e[1])
            elif e[0] == "dump":
                dumps.append(e[1])
            else:
                junk += e[1]
    rst.value(0)
    return fa, sums, dumps, junk


def run(bitstream, freqs=FREQS, wins=4):
    board.load(bitstream, {PIN_RST: 0})
    print("config done:", bitstream)
    for f in freqs:
        fa, sums, dumps, junk = measure(f, wins)
        ua = ub = 0
        for s in sums:
            ua |= s["fa"]
            ub |= s["fb"]
        print("f = %.3f MHz: %d windows, %d dumps, %d junk bytes, fail A %s, fail B %s" % (
            fa / 1e6, len(sums), len(dumps), junk,
            ",".join(rd.tile_name(t) for t in rd.tiles(ua)) or "-",
            ",".join(rd.tile_name(t) for t in rd.tiles(ub)) or "-"))
        if not sums:
            print("  NO FRAMES: design not running (config / clock / reset / UART pins?)")
        for s in sums:
            print("  " + rd.fmt_sum(s))
        for d in dumps:
            print("  " + rd.fmt_dump(d).replace("\n", "\n  "))
