# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# gf180_board (MicroPython on the board RP2040): load a fabric bitstream over passive SPI while chosen GPIOs stay
# driven, so no design input floats when the design starts; partial packets into a running design; config flash ID.
import time
import machine
from machine import Pin

PIN_CLK, PIN_RST_N, PIN_MODE, PIN_BUSY = 0, 1, 2, 3
PIN_MISO, PIN_CS_N, PIN_SCK, PIN_MOSI = 4, 5, 6, 7
FABRIC_PINS = range(8, 14)        # GP8..13 = fpga[47..42]
SPI_PASSIVE = 1                   # fpga_mode
SPI_BAUD = 1_000_000
CONFIG_CLK = 10_000_000
PWM_DUTY = 32768                  # 50 %
RST_MS = 10
BUSY_TIMEOUT_MS = 2000
WORD_BYTES = 4
CLK_PER_SCK = 10                  # receiver oversamples SCK: keep >= 8 chip clocks per SPI bit
FLASH_BAUD = 1_000_000
FLASH_JEDEC = b"\x9f"
JEDEC_LEN = 3


def set_clock(f):
    return machine.PWM(Pin(PIN_CLK), freq=f, duty_u16=PWM_DUTY).freq()


def _spi(baud, phase):
    return machine.SPI(0, baudrate=baud, polarity=0, phase=phase, bits=8, firstbit=machine.SPI.MSB,
                       sck=Pin(PIN_SCK), mosi=Pin(PIN_MOSI), miso=Pin(PIN_MISO))


def _wait_busy():
    busy = Pin(PIN_BUSY, Pin.IN)
    t0 = time.ticks_ms()
    while busy.value():
        if time.ticks_diff(time.ticks_ms(), t0) > BUSY_TIMEOUT_MS:
            raise RuntimeError("fpga_busy stuck high: configuration not done")
        time.sleep_ms(1)


def load(path, hold={}, clk=CONFIG_CLK, before=None):
    """configure the fabric from `path`; hold = {gpio: level} stays driven, the other fabric pins are inputs.
    before(): called after the pin setup, right before the bitstream is sent (e.g. to arm edge counters)."""
    for p in FABRIC_PINS:
        if p in hold:
            Pin(p, Pin.OUT, value=hold[p])
        else:
            Pin(p, Pin.IN)
    with open(path, "rb") as f:
        data = memoryview(f.read())
    cs = Pin(PIN_CS_N, Pin.OUT, value=1)
    Pin(PIN_MODE, Pin.OUT, value=SPI_PASSIVE)
    rst = Pin(PIN_RST_N, Pin.OUT, value=0)
    spi = _spi(SPI_BAUD, 1)
    set_clock(CONFIG_CLK)
    time.sleep_ms(RST_MS)
    rst.value(1)
    if before:
        before()
    # CS low for the whole file: the config flash on these wires takes the first byte after a CS edge as a command and
    # some commands corrupt the word (0x92: dual I/O read ID)
    cs.value(0)
    spi.write(data)
    cs.value(1)
    _wait_busy()
    return set_clock(clk)


def load_partial(data, clk):
    """send a partial packet (bytes, tools/bit_partial.py) into the running chip: no chip reset, clock unchanged.
    One CS-low transfer; whole words only (the receiver's bit counter survives CS high, only chip reset clears it);
    first byte 0x00 (config flash NOP). The chip's pads are high-Z from sync to desync. Returns the SPI baud asked."""
    if len(data) % WORD_BYTES or data[0]:
        raise ValueError("packet must be whole words starting with 0x00")
    baud = clk // CLK_PER_SCK
    cs = Pin(PIN_CS_N, Pin.OUT, value=1)
    spi = _spi(baud, 1)
    cs.value(0)
    spi.write(data)
    cs.value(1)
    _wait_busy()
    return baud


def jedec():
    """config flash JEDEC ID (hex): holds the chip in reset (its SPI pins high-Z) and leaves it there. Fabric config
    latches and fabric flops are not reset, but pads stay high-Z until the next desync (e.g. an empty packet)."""
    Pin(PIN_RST_N, Pin.OUT, value=0)
    cs = Pin(PIN_CS_N, Pin.OUT, value=1)
    time.sleep_ms(RST_MS)
    spi = _spi(FLASH_BAUD, 0)
    b = bytearray(JEDEC_LEN)
    cs.value(0)
    spi.write(FLASH_JEDEC)
    spi.readinto(b, 0)
    cs.value(1)
    return b.hex()


def release():
    """chip out of reset (after jedec())."""
    Pin(PIN_RST_N, Pin.OUT, value=1)
