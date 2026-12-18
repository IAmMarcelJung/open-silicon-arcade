import gc
import os
import time
import machine
from winbond import W25QFlash

def upload_bitstream(bitstream, freq=25_175_000, mode=None, fetch=None):
    # mode  (FPGA_MODE,    GPIO2): None=read strap (FPGA-only default),
    #                              1=peripheral (RP2040 feeds bitstream, needed
    #                              for the Doom flow), 0=controller.
    # fetch (FETCH_ENABLE, GPIO3): None=read strap (keeps CPU halted, FPGA-only),
    #                              1=drive high so the CV32E40X runs (Doom),
    #                              0=drive low (CPU halted).

    print(f"machine freq: {machine.freq()}")

    # Setup
    clock   = machine.Pin(0, machine.Pin.OUT)
    reset_n = machine.Pin(1, machine.Pin.OUT)

    # SPI
    fpga_miso = machine.Pin(4, machine.Pin.IN)
    fpga_cs_n = machine.Pin(5, machine.Pin.OUT)
    fpga_sclk = machine.Pin(6, machine.Pin.OUT)
    fpga_mosi = machine.Pin(7, machine.Pin.OUT)

    fpga_spi = machine.SPI(
        mosi=fpga_mosi,
        sck=fpga_sclk,
        miso=fpga_miso,
        polarity=0,
        phase=1,
        baudrate=1_000_000, # Let's try 1 MBaud/s
        bits=8,
        firstbit=machine.SPI.MSB,
    )

    # Mode/fetch straps: read by default, or driven when requested (Doom needs
    # mode=1 peripheral and fetch=1 so the CPU runs).
    if mode is None:
        fpga_mode = machine.Pin(2, machine.Pin.IN)
    else:
        fpga_mode = machine.Pin(2, machine.Pin.OUT, value=mode)
    if fetch is None:
        fetch_enable = machine.Pin(3, machine.Pin.IN)
    else:
        fetch_enable = machine.Pin(3, machine.Pin.OUT, value=fetch)

    config_busy = machine.Pin(16, machine.Pin.IN)
    core_sleep  = machine.Pin(17, machine.Pin.IN)

    print(f"fpga_mode: {fpga_mode.value()}")
    print(f"fetch_enable: {fetch_enable.value()}")
    print(f"config_busy: {config_busy.value()}")
    print(f"core_sleep: {core_sleep.value()}")

    print(f"Starting the clock!")
    
    pwm0 = machine.PWM(clock, freq=20_000_000, duty_u16=32768) # 50% duty
    print(f"Greyhound clock: {pwm0.freq()}")

    print(f"Reset!")

    reset_n(0)
    time.sleep_ms(_RESET_HOLD_MS)
    _release_reset(pwm0)

    def write_bitstream_spi(filename, spi_master, cs, active_low=True):
        with open(filename, 'br') as f:
            data = f.read(4)
            while data:
                try:
                    cs(not active_low)
                    spi_master.write(data)
                finally:
                    cs(active_low)
                
                # Next word
                data = f.read(4)

    print(f"Writing the bitstream '{bitstream}'!")
    write_bitstream_spi(bitstream, fpga_spi, fpga_cs_n)

    pwm0 = machine.PWM(clock, freq=freq, duty_u16=32768) # 50% duty
    print(f"Greyhound clock: {pwm0.freq()}")


# ── SoC boot-flash programmer (Winbond W25Q*JV, 4..16 MB) via RP2040 ────────
#
# The RP2040 shares the SoC's QSPI boot-flash bus (greyhound-main-pcb):
#   FLASH_CLK = GPIO10        FLASH_CS_N = GPIO11
#   FLASH_IO0 = GPIO12 (DI)   FLASH_IO1  = GPIO13 (DO)
#   FLASH_IO2 = GPIO14 (WP#)  FLASH_IO3  = GPIO15 (HOLD#)
#
# The SoC is held in reset (project_rst = GPIO1, active low) and fetch is
# disabled (GPIO3) so the SoC never drives the bus; the RP2040 then programs
# the flash as a single-bit SPI master.  This pin assignment does not line up
# with an RP2040 hardware-SPI block (MOSI would need GPIO11/15), so SoftSPI
# (bit-banged) is used.  WP#/HOLD# are held high for normal operation.
#
# W25Q*JV: 256-byte pages, 4 KB sectors, 3-byte addresses, JEDEC ID EF tt xx with
# tt = 40 (-IQ/-JQ, QE set at the factory) or 70 (-IM/-JM = the DTR parts, QE 0 at the factory:
# program_flash sets it) and xx (hex) = log2(bytes): 16 = W25Q32JV (4 MB, the board's chip),
# 17 = W25Q64JV (8 MB), 18 = W25Q128JV (16 MB = the SoC's 24-bit XIP window).  The size comes
# from the ID.

_PAGE       = 256
_SECTOR     = 4096
_JEDEC_MFR      = 0xEF
_JEDEC_TYPE_IQ  = 0x40
_JEDEC_TYPE_DTR = 0x70
_JEDEC_TYPES    = (_JEDEC_TYPE_IQ, _JEDEC_TYPE_DTR)
_JEDEC_CAP_MIN  = 0x16
_JEDEC_CAP_MAX  = 0x18
_JEDEC_EXPECT   = "EF 40/70 16/17/18"
_MB             = 1024 * 1024
_MBIT_PER_MB    = 8


def _jedec_size(jid):
    """Flash bytes for a supported W25Q*JV JEDEC ID, else 0."""
    if (len(jid) == 3 and jid[0] == _JEDEC_MFR and jid[1] in _JEDEC_TYPES
            and _JEDEC_CAP_MIN <= jid[2] <= _JEDEC_CAP_MAX):
        return 1 << jid[2]
    return 0

_CMD_WREN  = 0x06
_CMD_RDSR1 = 0x05
_CMD_RDSR2 = 0x35   # read status register-2 (holds the QE bit, S9)
_CMD_WRSR2 = 0x31   # write status register-2
_CMD_READ  = 0x03
_CMD_PP    = 0x02
_CMD_SE    = 0x20   # 4 KB sector erase
_CMD_WRDI  = 0x04   # write disable
_CMD_JEDEC = 0x9F
_CMD_CRMR  = 0xFF   # continuous-read mode reset
_CMD_RSTEN = 0x66   # software reset enable
_CMD_RST   = 0x99   # software reset

_JEDEC_RETRIES = 3  # reset+reread attempts before giving up on the JEDEC ID

_SR2_QE    = 0x02   # Quad Enable bit in status register-2

# Keep control pins alive for the session (GPIO config persists regardless,
# but holding references avoids any surprise from GC).
_flash_hold = []


def _flash_bus():
    """Take over the shared flash bus (SoC unpowered): hold the SoC in reset, return (spi, cs)."""
    # FETCH_ENABLE (GPIO3) is a jumper, so we don't drive it.
    reset_n = machine.Pin(1, machine.Pin.OUT, value=0)       # hold SoC in reset
    # No clock: the SoC is unpowered, a running clock only feeds its IO ring.
    clk     = machine.Pin(0, machine.Pin.OUT, value=0)
    wp_n    = machine.Pin(14, machine.Pin.OUT, value=1)      # WP#  high
    hold_n  = machine.Pin(15, machine.Pin.OUT, value=1)      # HOLD# high
    cs      = machine.Pin(11, machine.Pin.OUT, value=1)
    spi = machine.SoftSPI(
        baudrate=2_000_000, polarity=0, phase=0,
        sck=machine.Pin(10), mosi=machine.Pin(12), miso=machine.Pin(13),
    )
    _flash_hold[:] = [reset_n, clk, wp_n, hold_n, cs]
    return spi, cs


def _release_flash_bus():
    """Tri-state the shared flash pins (GPIO10..15) so the SoC can own the bus.

    Must be called before deasserting project_rst — otherwise the RP2040 and the
    SoC's QSPI XIP controller would both drive FLASH_CLK/CS_N/IO and fight.  The
    flash's pull-ups keep CS# deasserted during the brief hand-over.
    """
    for gp in (10, 11, 12, 13, 14, 15):
        machine.Pin(gp, machine.Pin.IN)   # high-Z
    _flash_hold[:] = [p for p in _flash_hold
                      if not isinstance(p, machine.SoftSPI)]


def _xfer(spi, cs, out, nread=0):
    cs(0)
    try:
        spi.write(bytes(out))
        return spi.read(nread) if nread else b""
    finally:
        cs(1)


def _wren(spi, cs):
    _xfer(spi, cs, (_CMD_WREN,))


def _wait_wip(spi, cs, timeout_ms=60_000):
    t0 = time.ticks_ms()
    while _xfer(spi, cs, (_CMD_RDSR1,), 1)[0] & 0x01:
        if time.ticks_diff(time.ticks_ms(), t0) > timeout_ms:
            raise RuntimeError("flash WIP timeout")
        time.sleep_ms(1)


def _addr3(a):
    return ((a >> 16) & 0xFF, (a >> 8) & 0xFF, a & 0xFF)


def _flash_reset(spi, cs):
    # Chip is never power-cycled (stays powered while SoC jumpers pulled), so a
    # continuous-read mode left over from boot persists and makes the first 0x9F
    # get eaten as a mode/addr byte -> garbage JEDEC (e.g. 0D 09 01). Reset it.
    _xfer(spi, cs, (_CMD_CRMR, _CMD_CRMR))   # continuous-read mode reset (1-1-1/4-4-4)
    _xfer(spi, cs, (_CMD_RSTEN,))
    _xfer(spi, cs, (_CMD_RST,))
    time.sleep_us(50)                         # tRST recovery


def flash_id(spi=None, cs=None):
    if spi is None:
        return _bus_scoped(lambda: flash_id(*_flash_bus()))()
    jid = _xfer(spi, cs, (_CMD_JEDEC,), 3)
    size = _jedec_size(jid)
    print("JEDEC ID:", " ".join("%02X" % b for b in jid),
          "(W25Q%dJV, %d MB, OK)" % (size * _MBIT_PER_MB // _MB, size // _MB) if size
          else "(UNEXPECTED, expected %s)" % _JEDEC_EXPECT)
    return jid


def flash_set_qe(spi=None, cs=None):
    """Set the flash's Quad Enable (QE) bit, required for XIP boot.

    The SoC's EF_QSPI_XIP_CTRL boots with QUAD I/O FAST READ (0xEB), which only
    works if the flash's QE bit (status register-2, S9) is set.  The single-bit
    programmer never sets it, so a freshly-programmed chip reads garbage at boot.
    QE is non-volatile, so this persists.  Returns True if QE is set afterwards.
    """
    if spi is None:
        return _bus_scoped(lambda: flash_set_qe(*_flash_bus()))()
    sr2 =_xfer(spi, cs, (_CMD_RDSR2,), 1)[0]
    if sr2 & _SR2_QE:
        print("flash QE already set (SR2=0x%02X)" % sr2)
        return True
    _wren(spi, cs)
    _xfer(spi, cs, (_CMD_WRSR2, sr2 | _SR2_QE))
    _wait_wip(spi, cs)
    sr2 = _xfer(spi, cs, (_CMD_RDSR2,), 1)[0]
    print("flash QE %s (SR2=0x%02X)" % ("set" if sr2 & _SR2_QE else "FAILED to set", sr2))
    return sr2 & _SR2_QE != 0


def flash_soft_reset():
    """Flash software reset only (0xFF x2, 0x66, 0x99), no reads, SoC unpowered.

    Clears the flash's volatile state (continuous-read M bits, burst-wrap W6-W4,
    volatile SR, WEL, suspend) without a power cycle; JEDEC/SR reads don't show
    the wrap or suspend state.  Refuses while the SoC rail is live."""
    soc_quiesce(verbose=False)
    if soc_rail(verbose=False):
        raise RuntimeError("SoC rail live: flash bus belongs to the SoC (make soc-off)")
    _bus_scoped(lambda: _flash_reset(*_flash_bus()))()
    print("flash software reset done")


def flash_diag(freq=25_175_000):
    """Triage a dead flash bus (JEDEC 00 00 00 / FF FF FF).

    Probes the MISO idle level and retries the JEDEC read at several SoftSPI
    speeds, with the SoC clock both running and stopped.  Prints a verdict.
    Ends in the SoC-off pin state (soc_park_off).
    """
    _bus_scoped(_flash_diag)(freq)


def _flash_diag(freq):
    # Hold SoC in reset, WP#/HOLD# high, CS# idle high.
    reset_n = machine.Pin(1,  machine.Pin.OUT, value=0)
    wp_n    = machine.Pin(14, machine.Pin.OUT, value=1)
    hold_n  = machine.Pin(15, machine.Pin.OUT, value=1)
    cs      = machine.Pin(11, machine.Pin.OUT, value=1)

    # 1) MISO idle level with CS# HIGH (flash deselected -> DO is high-Z).
    #    A wired+powered flash with the usual pull-up reads 1; a dead/unwired
    #    or unpowered bus reads 0.  Stuck-1 here but 00 JEDEC = CS/DI/CLK fault.
    miso = machine.Pin(13, machine.Pin.IN)
    print("MISO idle (CS# high):", miso.value(),
          "  <- 0 suggests no power / no ground / DO unwired" if miso.value() == 0
          else "  <- pulled up, flash likely powered")

    def try_jedec(baud, clock_on):
        if clock_on:
            machine.PWM(machine.Pin(0), freq=freq, duty_u16=_CLK_DUTY_HALF)
        else:
            machine.Pin(_PIN_CLK, machine.Pin.OUT, value=0)   # SIO takes the pin off PWM
        spi =machine.SoftSPI(baudrate=baud, polarity=0, phase=0,
                              sck=machine.Pin(10), mosi=machine.Pin(12),
                              miso=machine.Pin(13))
        jid = _xfer(spi, cs, (_CMD_JEDEC,), 3)
        print("  baud=%-9d clock=%-3s -> %s" %
              (baud, "on" if clock_on else "off",
               " ".join("%02X" % b for b in jid)),
              "OK" if _jedec_size(jid) else "")
        return jid

    print("JEDEC read sweep (expect %s):" % _JEDEC_EXPECT)
    hits = []
    for clock_on in (True, False):
        for baud in (2_000_000, 500_000, 100_000):
            if _jedec_size(try_jedec(baud, clock_on)):
                hits.append((baud, clock_on))
    if hits:
        print("FLASH ALIVE at", hits, "-- update _flash_bus to match.")
    else:
        print("No JEDEC match. Check, in order: (1) SoC board 3V3 powered,")
        print("(2) RP2040 GND tied to SoC GND, (3) GPIO10/11/12/13 ->")
        print("CLK/CS#/DI/DO wiring, (4) reset truly tri-states SoC flash pads.")


def flash_pins_probe():
    """Decide WHY the flash bus is dead, using only the RP2040 (no meter).

    Holds the SoC in reset, then reads each flash pin three ways: floating,
    with an internal pull-down, and with an internal pull-up.  Interpretation:
      * follows the internal pull (0 then 1)  -> pin FLOATS: nothing else is
        driving it (flash unpowered/unwired, or that Pico GPIO not connected).
      * stuck regardless of the internal pull -> something EXTERNAL drives it
        hard: either the flash/board pull-ups (flash is powered & wired) or the
        SoC still driving the bus in reset (contention).
    """
    machine.Pin(1, machine.Pin.OUT, value=0)        # hold SoC in reset
    names = {10: "CLK", 11: "CS#", 12: "DI/IO0", 13: "DO/IO1",
             14: "WP#/IO2", 15: "HOLD#/IO3"}
    print("Flash-bus pin probe (SoC held in reset):")
    for gp, name in names.items():
        flt = machine.Pin(gp, machine.Pin.IN).value()
        pd  = machine.Pin(gp, machine.Pin.IN, machine.Pin.PULL_DOWN).value()
        pu  = machine.Pin(gp, machine.Pin.IN, machine.Pin.PULL_UP).value()
        machine.Pin(gp, machine.Pin.IN)             # leave high-Z
        if pd == 0 and pu == 1:
            verdict = "FLOATS (nothing driving -- unpowered/unwired)"
        elif pd == pu == 1:
            verdict = "driven HIGH (external pull-up -> wired & powered)"
        elif pd == pu == 0:
            verdict = "driven LOW (SoC contention? or hard pull-down)"
        else:
            verdict = "indeterminate"
        print("  GPIO%-2d %-9s float=%d pd=%d pu=%d  %s"
              % (gp, name, flt, pd, pu, verdict))
    print("If CS#/CLK FLOAT -> flash not reached (power/ground/wiring).")
    print("If they're driven HIGH -> bus is wired+powered; suspect DI/DO swap")
    print("or that reset doesn't tri-state the SoC pads.")


# ── SoC supply relay (board/soc_power.sh switches breakout J4/J5) ────────────
_PIN_CLK       = 0                         # project_clk
_PIN_RESET_N   = 1                         # project_rst, active low
_PIN_STRAPS    = (2, 3)                    # FPGA_MODE, FETCH_ENABLE: breakout jumpers, never driven
_PIN_FPGA_MISO = 4
_PIN_FPGA_OUT  = (5, 6, 7)                 # fpga_cs_n, sclk, mosi
_PIN_SOC_RX    = 8                         # Pico UART TX -> SoC SER_RX
_PIN_FLASH     = (10, 11, 12, 13, 14, 15)
_PIN_FLASH_CLK = 10                        # SoC pad has no OE
_PIN_FETCH_EN  = 3                         # strap; its pull-up hangs off the J4 rail
# Driven LOW while the rails are off: the main-board pull-ups on these nets (flash R7/R10/R11/
# R12/R19/R22; FPGA flash R1-R6 if JP1-JP4 are bridged) sit on the always-on +3V3 and would feed
# the unpowered SoC IO ring through its pad ESD diodes.  Released (high-Z) before the rails return.
_PIN_PARK_LOW  = (_PIN_FPGA_MISO,) + _PIN_FPGA_OUT + _PIN_FLASH
_PIN_SOC_LAST  = 17                        # GPIO0..17 reach the SoC (main-board RP2040 sheet)
_CLK_DUTY_HALF = 32768
_RESET_HOLD_MS = 10                        # clocked reset before any release
_CLK_STOP_US   = 10                        # > 1 clock period down to 100 kHz
_RESET_RELEASE_US = 100                    # >> RESET edge (Pico ~60 Ohm x C2 100 nF ~ 6 us)
_PULL_SETTLE_MS = 1
_RAIL_OFF_WAIT_MS = 5000                   # off check: no bleed, the rail only decays by leakage
_RAIL_POLL_MS  = 100


def _set_sys_hz(hz):
    """Change clk_sys only when needed: a change retimes a running clock PWM."""
    if machine.freq() != hz:
        machine.freq(hz)


def _sys_clock_for(freq):
    """Above _EXACT_CLK_MIN_HZ run clk_sys at 4 (or 2) x freq so the PWM is exact, 50% duty.
    Below it the default (25.175 MHz requests give 125/5 = 25.0 MHz, as before)."""
    if freq < _EXACT_CLK_MIN_HZ:
        _set_sys_hz(_SYS_HZ_DEFAULT)
        return
    for k in (_SYS_PER_SOC_CLK, _SYS_PER_SOC_CLK // 2):
        if k * freq <= _SYS_HZ_MAX:
            _set_sys_hz(k * freq)
            return


def soc_quiesce(verbose=True):
    """Stop driving the SoC: reset low, clock stopped low, every other SoC-facing pin high-Z.
    Safe with the rails on or off; run before every relay switch."""
    machine.Pin(_PIN_RESET_N, machine.Pin.OUT, value=0)
    machine.Pin(_PIN_CLK, machine.Pin.OUT, value=0)   # SIO takes the pin off PWM
    for gp in _PIN_STRAPS + _PIN_PARK_LOW + (_PIN_SOC_RX,):
        machine.Pin(gp, machine.Pin.IN)
    _flash_hold[:] = []
    _set_sys_hz(_SYS_HZ_DEFAULT)     # flash programming timing assumes the default clk_sys
    if verbose:
        print("SoC quiesced: reset low, clock stopped, bus pins high-Z")


def _park_low():
    for gp in _PIN_PARK_LOW:
        machine.Pin(gp, machine.Pin.OUT, value=0)


def soc_park_off():
    """SoC-off pin state: reset, clock and the pulled-up bus nets driven LOW, so neither a Pico pin
    nor an always-on board pull-up feeds the unpowered SoC.  A rail that reads live gets
    soc_quiesce only (the flash CLK pad has no OE: no LOW against a powered SoC)."""
    soc_quiesce(verbose=False)
    if soc_rail(verbose=False):
        print("SoC rail reads live: pins high-Z (quiesced), not parked LOW")
        return False
    _park_low()
    print("SoC parked off: reset, clock, flash + FPGA bus LOW")
    return True


def _pull_read(gp, pull):
    pin = machine.Pin(gp, machine.Pin.IN, pull)
    time.sleep_ms(_PULL_SETTLE_MS)
    return pin.value()


def soc_rail(verbose=True):
    """SoC supply state from the FETCH_ENABLE strap line (pull-up off the J4
    rail): 1 = on, 0 = off (or FETCH_ENABLE jumper low).  See soc_power_check."""
    rail = _pull_read(_PIN_FETCH_EN, machine.Pin.PULL_DOWN)
    machine.Pin(_PIN_FETCH_EN, machine.Pin.IN)
    if verbose:
        print("SoC supply check: %s" % ("ON (strap pull-up live)" if rail
                                        else "OFF (strap line dead; or FETCH_ENABLE jumper low)"))
    return rail


def _rail_poll(window_ms, stop0=False):
    """Strap samples over window_ms (stop0: until the first 0): (ms of the first 0 or None,
    samples that read 1, samples)."""
    t0 = time.ticks_ms()
    first0 = None
    ones = n = 0
    while True:
        dt = time.ticks_diff(time.ticks_ms(), t0)
        if dt >= window_ms:
            break
        v = soc_rail(verbose=False)
        n += 1
        ones += v
        if not v and first0 is None:
            first0 = dt
            if stop0:
                break
        time.sleep_ms(_RAIL_POLL_MS)
    return first0, ones, n


def soc_rail_watch(park, window_ms=_RAIL_OFF_WAIT_MS):
    """Back-power check, rails OFF only (pico.mk soc-backpower checks the relay first): poll the
    FETCH_ENABLE strap (pull-up on the switched rail) with the SoC-facing pins high-Z (park=False)
    or parked LOW (park=True).  A strap that keeps reading 1 = the rail is held above ~2 V."""
    soc_quiesce(verbose=False)
    if park:
        _park_low()
    first0, ones, n = _rail_poll(window_ms)
    print("rail watch, pins %s, %d ms: strap 1 in %d/%d samples, first 0 at %s"
          % ("LOW" if park else "high-Z", window_ms, ones, n,
             "%d ms" % first0 if first0 is not None else "never"))
    return first0


def _clock_reset_hold(freq):
    """Clocked reset: reset LOW, clk_sys for freq, then the clock PWM, held _RESET_HOLD_MS.
    clk_sys is set before the PWM starts: no retiming once the SoC may leave reset."""
    machine.Pin(_PIN_RESET_N, machine.Pin.OUT, value=0)
    _sys_clock_for(freq)
    pwm = machine.PWM(machine.Pin(_PIN_CLK), freq=freq, duty_u16=_CLK_DUTY_HALF)
    _flash_hold.append(pwm)
    time.sleep_ms(_RESET_HOLD_MS)
    return pwm


def _release_reset(pwm):
    """Release RESET with the clock stopped LOW, then restart it.  The SoC has no reset
    synchroniser (pad -> async-reset flops) and C2 (100 nF) slows the RESET edge to ~6 us:
    with the clock running, a release near an edge leaves reset unevenly across the die."""
    pwm.duty_u16(0)                 # double-buffered: low from the next period on, no runt pulse
    time.sleep_us(_CLK_STOP_US)
    machine.Pin(_PIN_RESET_N, machine.Pin.OUT, value=1)
    time.sleep_us(_RESET_RELEASE_US)
    pwm.duty_u16(_CLK_DUTY_HALF)    # full periods from the next wrap


def soc_power_check(expect_on, freq=25_175_000):
    """Verify the SoC supply really switched, via the FETCH_ENABLE strap line.

    The strap's pull-up hangs off the breakout 3V3 (J4): supply on + strap high
    reads 1 against the Pico pull-down; supply off, the dead rail reads 0 once it
    has decayed (no bleed resistor: polled up to _RAIL_OFF_WAIT_MS).  The flash
    CLK pad can't tell: an unpowered SoC clamps it low just like a powered one in
    reset (bench 2026-11-13).  Needs the FETCH_ENABLE jumper high, as every CPU bench does.
    off: judged with every pin high-Z, then parked (soc_park_off) for the off period.
    on:  releases the parked bus, then a clocked reset (clock running, reset LOW) for the boot step.
    """
    # A driven clock/flash bus feeds the IO ring and fakes a live rail (bench 2026-11-23).
    soc_quiesce()
    if not expect_on:
        first0, _, _ = _rail_poll(_RAIL_OFF_WAIT_MS, stop0=True)
        if first0 is None:
            raise RuntimeError("SoC supply not OFF after %d ms -- check relay wiring / back-power"
                               % _RAIL_OFF_WAIT_MS)
        print("SoC supply check: OFF (strap 0 after %d ms)" % first0)
        soc_park_off()
        return
    if not soc_rail():
        raise RuntimeError("SoC supply not ON -- check relay wiring / jumpers")
    pwm = _clock_reset_hold(freq)
    print("SoC in clocked reset: project_clk %d Hz" % pwm.freq())


_SIO_BASE     = 0xD0000000
_SIO_GPIO_IN  = 0x004
_SIO_GPIO_OUT = 0x010
_SIO_GPIO_OE  = 0x020
_PADS_GPIO0   = 0x4001C004                 # PADS_BANK0 GPIO0, stride 4
_PADS_STRIDE  = 4
_PAD_PUE      = 1 << 3
_PAD_PDE      = 1 << 2
_FUNC_UART    = 2
_FUNC_PWM     = 4
_FUNC_NULL    = 31
_PIN_NAMES = ("clk", "rst_n", "fpga_mode", "fetch_en", "fpga_miso", "fpga_cs_n", "fpga_sclk",
              "fpga_mosi", "ser_rx", "ser_tx", "fl_clk", "fl_cs_n", "fl_io0", "fl_io1", "fl_io2",
              "fl_io3", "cfg_busy", "core_sleep")


def soc_pins():
    """Read-only dump of the SoC-facing GPIOs: function, driven level or Z, pulls, pad level.
    Use `mpremote resume exec` (pico.mk pin-dump) to see the state the last command left."""
    pad_in = machine.mem32[_SIO_BASE + _SIO_GPIO_IN]
    out = machine.mem32[_SIO_BASE + _SIO_GPIO_OUT]
    oe = machine.mem32[_SIO_BASE + _SIO_GPIO_OE]
    names = {_FUNC_SIO: "sio", _FUNC_PWM: "pwm", _FUNC_UART: "uart", _FUNC_PIO1: "pio1", _FUNC_NULL: "null"}
    for gp in range(_PIN_SOC_LAST + 1):
        fn = machine.mem32[_GPIO_CTRL0 + gp * _GPIO_CTRL_STRIDE] & _FUNCSEL_MASK
        pad = machine.mem32[_PADS_GPIO0 + gp * _PADS_STRIDE]
        f = names.get(fn, str(fn))
        if fn == _FUNC_SIO:
            drv = "drive %d" % (out >> gp & 1) if oe >> gp & 1 else "Z"
        else:
            drv = f
        pull = ("pu" if pad & _PAD_PUE else "") + ("pd" if pad & _PAD_PDE else "")
        print("GPIO%-2d %-10s %-4s %-8s %-4s pad=%d" % (gp, _PIN_NAMES[gp], f, drv, pull or "-", pad_in >> gp & 1))


# def uart_capture(pin=9, freq=25_175_000, window_ms=400):
def uart_capture(pin=9, freq=1_000_000, window_ms=400):
    """Release reset and capture the SoC's very first UART bytes on GPIO9.

    The boot banner is printed once, right as reset lifts -- too early for
    `make console` to catch.  This asserts reset, starts listening, then lifts
    reset and measures the shortest pulse on the line (= 1 bit time) so we read
    the ACTUAL baud off the wire instead of guessing.  No bitstream is loaded;
    the two boot printfs happen before the fabric wait, so they still fire.
    """
    _release_flash_bus()                      # let the SoC own the flash (XIP boot)
    clk = machine.PWM(machine.Pin(0), freq=freq, duty_u16=32768)
    # RP2040 PWM is quantised, so report the clock ACTUALLY driven (the measured
    # baud below should match this clock / ((prescaler+1)*8), not the request).
    print("project_clk: requested %d Hz, PWM actual %d Hz" % (freq, clk.freq()))
    rst = machine.Pin(1, machine.Pin.OUT, value=0)   # hold in reset
    rx  = machine.Pin(pin, machine.Pin.IN)

    # Scan BOTH candidate UART pins (GPIO8 and GPIO9) so a TX/RX swap shows up.
    scan = (8, 9) if pin in (8, 9) else (pin,)
    pins   = {gp: machine.Pin(gp, machine.Pin.IN) for gp in scan}
    edges  = {gp: 0 for gp in scan}
    def mk(gp):
        return lambda t: edges.__setitem__(gp, edges[gp] + 1)
    for gp in scan:
        pins[gp].irq(mk(gp),
                     trigger=machine.Pin.IRQ_RISING | machine.Pin.IRQ_FALLING)

    idle_before = {gp: pins[gp].value() for gp in scan}
    time.sleep_ms(5)
    _release_reset(clk)                       # release reset -> CPU boots + prints

    mn = {gp: 1 << 30 for gp in scan}
    t0 = time.ticks_ms()
    while time.ticks_diff(time.ticks_ms(), t0) < window_ms:
        for gp in scan:
            for lv in (0, 1):
                d = machine.time_pulse_us(pins[gp], lv, 3000)
                if 0 < d < mn[gp]:
                    mn[gp] = d
    for gp in scan:
        pins[gp].irq(handler=None)

    print("UART TX should idle HIGH(1) and show edges on exactly one pin:")
    for gp in scan:
        msg = ""
        if edges[gp] and mn[gp] < (1 << 30):
            msg = "  <- TX HERE, ~%d baud" % (1_000_000 // mn[gp])
        print("  GPIO%d: idle=%d edges=%d minpulse=%s%s"
              % (gp, idle_before[gp], edges[gp],
                 ("%dus" % mn[gp]) if mn[gp] < (1 << 30) else "-", msg))
    live = [gp for gp in scan if edges[gp]]
    if not live:
        print("NO activity on either pin -> CPU not transmitting: IO-rail jumper "
              "not restored, CPU not fetching from flash, or writeChar blocked.")
    elif live == [8]:
        print("TX is on GPIO8, not GPIO9 -> uart_console has tx/rx SWAPPED; "
              "listen on GPIO8 (and Pico TX must move to GPIO9).")


def _bus_scoped(fn):
    """Flash-bus owners (SoC unpowered): on return, raise or Ctrl-C release PIO/DMA and
    leave the SoC-off pin state, never a driven bus or clock."""
    def run(*a, **k):
        try:
            return fn(*a, **k)
        finally:
            _pio_close()
            soc_park_off()
    return run


def _flash_open(pio=True):
    """Take the flash bus and check the JEDEC ID (SoC must be unpowered).  Returns spi, cs, flash bytes.

    pio=True: reads go through PIO+DMA if its self-test passes."""
    global _pio_why
    spi, cs = _flash_bus()
    # First read often returns garbage if the chip is stuck in continuous-read
    # from a prior boot; reset to a known state and retry before aborting.
    for _ in range(_JEDEC_RETRIES):
        _flash_reset(spi, cs)
        jid = flash_id(spi, cs)
        size = _jedec_size(jid)
        if size:
            if pio:
                _pio_open(spi, cs, jid)
            else:
                _pio_close()
                _pio_why = "pio=False"
            return spi, cs, size
    raise RuntimeError("unexpected flash JEDEC ID; aborting")


@_bus_scoped
def flash_backup(filename, size):
    """Save the boot-flash sectors an image of `size` bytes at 0 would erase.

    program_flash erases only whole 4 KB sectors spanned by the image, so
    programming this backup later restores the flash exactly.
    """
    length = (size + _SECTOR - 1) // _SECTOR * _SECTOR
    spi, cs, flash_size = _flash_open()
    length = min(length, flash_size)
    with open(filename, "wb") as f:
        buf = bytearray(_SECTOR)
        for a in range(0, length, _SECTOR):
            _read_into(spi, cs, a, buf)
            f.write(buf)
    print("Backup: %d B (0x000000..0x%06X) -> %s" % (length, length - 1, filename))


_BLOCK         = 65536   # 64 KB erase block
_BLOCK_PART    = 16384   # program_flash block buffer allocation unit
_CMD_BE64      = 0xD8    # 64 KB block erase
_SR1_WIP       = 0x01
_ERASE_POLL_MS = 1       # erase polls sleep; page program polls spin
# 64 KB erase once this many of a block's 16 sectors need erasing
# (typ. 4 KB erase 45 ms, 64 KB 150 ms; clean sectors are rewritten from RAM).
_BLOCK_ERASE_MIN_SECTORS = 4
_KB            = 1024
_BLANK_PAGE    = b"\xff" * _PAGE
_BLANK_SECTOR  = b"\xff" * _SECTOR

# Sector plan.
_S_SAME, _S_PROG, _S_ERASE = 0, 1, 2


# Fast reads: PIO 1-bit SPI mode 0 + DMA; SoftSPI keeps commands, erase and program.
_PIO_SM_ID        = 4            # PIO1 SM0
_PIO_BLOCK        = 1
_PIO_CYC_PER_BIT  = 4            # 2 instructions x 2 cycles
_PIO_SPI_HZ       = 15_625_000   # 125 MHz / 8; W25Q 0x03 read max 50 MHz
_PIO1_BASE        = 0x50300000
_PIO_TXF0         = 0x10
_PIO_RXF0         = 0x20
_DREQ_PIO1_TX0    = 8
_DREQ_PIO1_RX0    = 12
_BYTE_TO_OSR_TOP  = 24           # sm.put shift: MSB-first byte in OSR[31:24]
_GPIO_CTRL0       = 0x40014004   # IO_BANK0 GPIO0_CTRL, stride 8
_GPIO_CTRL_STRIDE = 8
_FUNCSEL_MASK     = 0x1F
_FUNC_SIO         = 5
_FUNC_PIO1        = 7
_PIO_OUT_PINS     = (10, 12)     # SCK, MOSI; MISO (13) is read without a mux switch
_PIO_TIMEOUT_MS   = 1000
_PIO_SELFTEST     = 4 * _SECTOR  # bytes compared against SoftSPI before PIO is trusted
_CMP_CHUNK        = 1024         # small compare buffers: the heap is fragmented
_JEDEC_LEN        = 3

_pio_rd = None                   # active _PioRead, or None -> SoftSPI reads
_pio_why = "not opened"          # read-path note for program_flash output


def _pio_mux(func):
    for gp in _PIO_OUT_PINS:
        a = _GPIO_CTRL0 + gp * _GPIO_CTRL_STRIDE
        machine.mem32[a] = (machine.mem32[a] & ~_FUNCSEL_MASK) | func


class _PioRead:
    """Command header by CPU, data phase by DMA; pins are muxed to PIO only inside xfer."""

    def __init__(self):
        import rp2

        @rp2.asm_pio(sideset_init=rp2.PIO.OUT_LOW, out_init=rp2.PIO.OUT_LOW,
                     out_shiftdir=rp2.PIO.SHIFT_LEFT, in_shiftdir=rp2.PIO.SHIFT_LEFT,
                     autopull=True, pull_thresh=8, autopush=True, push_thresh=8)
        def spi_mode0():
            out(pins, 1).side(0)[1]      # noqa: F821 (PIO asm names)
            in_(pins, 1).side(1)[1]      # noqa: F821

        self.rp2, self.prog = rp2, spi_mode0
        self.sm = rp2.StateMachine(_PIO_SM_ID, spi_mode0, freq=_PIO_SPI_HZ * _PIO_CYC_PER_BIT,
                                   sideset_base=machine.Pin(10), out_base=machine.Pin(12),
                                   in_base=machine.Pin(13))
        _pio_mux(_FUNC_SIO)               # SoftSPI owns the pins between transfers
        self.sm.active(1)
        self.tx, self.rx = rp2.DMA(), rp2.DMA()
        self.txc = self.tx.pack_ctrl(size=0, inc_read=False, inc_write=False, treq_sel=_DREQ_PIO1_TX0)
        self.rxc = self.rx.pack_ctrl(size=0, inc_read=False, inc_write=True, treq_sel=_DREQ_PIO1_RX0)
        self.txw = self.tx.pack_ctrl(size=0, inc_read=True, inc_write=False, treq_sel=_DREQ_PIO1_TX0)
        self.rxw = self.rx.pack_ctrl(size=0, inc_read=False, inc_write=False, treq_sel=_DREQ_PIO1_RX0)
        self.zero = bytearray(1)
        self.sink = bytearray(1)

    def close(self):
        """Free SM program + DMA channels: utils is re-imported without soft reset."""
        self.sm.active(0)
        self.tx.close()
        self.rx.close()
        self.rp2.PIO(_PIO_BLOCK).remove_program(self.prog)
        _pio_mux(_FUNC_SIO)

    def _xfer(self, cs, hdr, buf, write=False):
        """One transaction: CPU sends hdr (<= FIFO depth) and drops its echo, then DMA
        reads len(buf) bytes into buf, or (write) sends buf and drops the echo."""
        n = len(buf)
        cs(0)
        for b in hdr:
            self.sm.put(b, _BYTE_TO_OSR_TOP)
        for _ in hdr:
            self.sm.get()
        if write:
            self.rx.config(read=_PIO1_BASE + _PIO_RXF0, write=self.sink, count=n, ctrl=self.rxw, trigger=True)
            self.tx.config(read=buf, write=_PIO1_BASE + _PIO_TXF0, count=n, ctrl=self.txw, trigger=True)
        else:
            self.rx.config(read=_PIO1_BASE + _PIO_RXF0, write=buf, count=n, ctrl=self.rxc, trigger=True)
            self.tx.config(read=self.zero, write=_PIO1_BASE + _PIO_TXF0, count=n, ctrl=self.txc, trigger=True)
        t0 = time.ticks_ms()
        while self.rx.active():
            if time.ticks_diff(time.ticks_ms(), t0) > _PIO_TIMEOUT_MS:
                cs(1)
                raise RuntimeError("PIO DMA timeout")
        cs(1)

    def cmd_read(self, cs, hdr, buf):
        _pio_mux(_FUNC_PIO1)
        try:
            self._xfer(cs, hdr, buf)
        finally:
            _pio_mux(_FUNC_SIO)

    def read_into(self, cs, addr, buf):
        self.cmd_read(cs, (_CMD_READ,) + _addr3(addr), buf)

    def _cmd(self, cs, op):
        """Single-byte command, CPU only."""
        cs(0)
        self.sm.put(op, _BYTE_TO_OSR_TOP)
        self.sm.get()
        cs(1)

    def _wait_ready(self, cs):
        t0 = time.ticks_ms()
        while True:
            cs(0)
            self.sm.put(_CMD_RDSR1, _BYTE_TO_OSR_TOP)
            self.sm.put(0)
            self.sm.get()
            sr = self.sm.get()
            cs(1)
            if not sr & _SR1_WIP:
                return
            if time.ticks_diff(time.ticks_ms(), t0) > _PIO_TIMEOUT_MS:
                raise RuntimeError("flash WIP timeout (PIO program)")

    def program_sector(self, cs, addr, sector):
        """Page-program an erased 4 KB sector (bytearray); all-0xFF pages are skipped."""
        mv = memoryview(sector)
        _pio_mux(_FUNC_PIO1)
        try:
            for off in range(0, _SECTOR, _PAGE):
                if _is_blank_page(sector, off):
                    continue
                self._cmd(cs, _CMD_WREN)
                self._xfer(cs, (_CMD_PP,) + _addr3(addr + off), mv[off:off + _PAGE], write=True)
                self._wait_ready(cs)
        finally:
            _pio_mux(_FUNC_SIO)


def _pio_open(spi, cs, jid):
    """Enable PIO reads if they match SoftSPI (JEDEC + first _PIO_SELFTEST bytes); else stay on SoftSPI."""
    global _pio_rd, _pio_why
    if _pio_rd is None:
        try:
            _pio_rd = _PioRead()
        except Exception as e:            # no rp2.DMA / PIO busy -> SoftSPI fallback
            _pio_why = "PIO unavailable: %r" % e
            print(_pio_why + ", using SoftSPI")
            return False
    pj = bytearray(_JEDEC_LEN)
    _pio_rd.cmd_read(cs, (_CMD_JEDEC,), pj)
    ok = bytes(pj) == bytes(jid)
    soft = bytearray(_CMP_CHUNK)
    fast = bytearray(_CMP_CHUNK)
    for a in range(0, _PIO_SELFTEST, _CMP_CHUNK):
        _read_soft(spi, cs, a, soft)
        _pio_rd.read_into(cs, a, fast)
        ok = ok and soft == fast
    if not ok:
        _pio_why = "PIO self-test FAILED (JEDEC %s)" % " ".join("%02X" % b for b in pj)
        print(_pio_why + ", using SoftSPI")
        _pio_close()
        return False
    _pio_why = "self-test OK"
    print("PIO read %.1f MHz + DMA (self-test OK)" % (_PIO_SPI_HZ / _HZ_PER_MHZ))
    return True


def _pio_close():
    global _pio_rd
    if _pio_rd:
        _pio_rd.close()
        _pio_rd = None


def _read_into(spi, cs, addr, buf):
    if _pio_rd:
        _pio_rd.read_into(cs, addr, buf)
    else:
        _read_soft(spi, cs, addr, buf)


def _read_soft(spi, cs, addr, buf):
    cs(0)
    try:
        spi.write(bytes((_CMD_READ,) + _addr3(addr)))
        spi.readinto(buf)
    finally:
        cs(1)


def _wait_ready(spi, cs, sleep_ms=0, timeout_ms=60_000):
    t0 = time.ticks_ms()
    cmd = bytes((_CMD_RDSR1,))
    sr = bytearray(1)
    while True:
        cs(0)
        spi.write(cmd)
        spi.readinto(sr)
        cs(1)
        if not sr[0] & _SR1_WIP:
            return
        if time.ticks_diff(time.ticks_ms(), t0) > timeout_ms:
            raise RuntimeError("flash WIP timeout")
        if sleep_ms:
            time.sleep_ms(sleep_ms)


def _erase(spi, cs, cmd, addr):
    _wren(spi, cs)
    _xfer(spi, cs, (cmd,) + _addr3(addr))
    _wait_ready(spi, cs, _ERASE_POLL_MS)


def _is_blank_page(sector, off):
    return sector[off:off + _PAGE] == _BLANK_PAGE


def _program_sector(spi, cs, addr, sector, pio=True):
    """Page-program an erased 4 KB sector; all-0xFF pages are skipped."""
    if pio and _pio_rd:
        _pio_rd.program_sector(cs, addr, sector)
        return
    mv = memoryview(sector)
    for off in range(0, _SECTOR, _PAGE):
        if _is_blank_page(sector, off):
            continue
        _wren(spi, cs)
        cs(0)
        spi.write(bytes((_CMD_PP,) + _addr3(addr + off)))
        spi.write(mv[off:off + _PAGE])
        cs(1)
        _wait_ready(spi, cs)


def program_flash(filename, base=0, verify=True, boot=False, freq=25_175_000, pio=True):
    """Program `filename` into the SoC boot flash at `base`, touching only changed sectors.

    Per 64 KB block: one USB read of the image chunk, then each 4 KB sector is
    compared with the flash: equal -> skip, flash blank -> program, else erase
    (64 KB erase if enough sectors in the block are dirty) + program.  Flash bytes
    outside the image in partly covered sectors are kept.  verify reads written
    sectors back and compares them with RAM (unchanged ones were compared already).
    Set boot=True to release the SoC afterwards (or call boot_soc()).
    base < 0: from the chip end (JEDEC size), e.g. -4096 = the last sector (settings record:
    0x3FF000 on the 4 MB W25Q32JV, 0x7FF000 on 8 MB, 0xFFF000 on 16 MB).
    pio: PIO+DMA reads; page program via PIO only with verify (failed sector -> SoftSPI rewrite).
    Ends (also on error / Ctrl-C) in the SoC-off pin state: soc_park_off.
    """
    _program_flash(filename, base, verify, pio)
    if boot:
        boot_soc(freq)
    else:
        print("Done. SoC in reset, bus parked -- soc-on / boot_soc() runs the SoC.")


@_bus_scoped
def _program_flash(filename, base, verify, pio):
    gc.collect()
    # Block buffer in parts: after `import utils` the Pico heap rarely has 64 KB contiguous.
    parts = [bytearray(_BLOCK_PART) for _ in range(_BLOCK // _BLOCK_PART)]
    pmv = [memoryview(b) for b in parts]
    sec = [pmv[k * _SECTOR // _BLOCK_PART][k * _SECTOR % _BLOCK_PART:][:_SECTOR]
           for k in range(_BLOCK // _SECTOR)]
    old = bytearray(_SECTOR)
    cur = bytearray(_SECTOR)                  # copy of one block sector; slices would allocate
    spi, cs, flash_size = _flash_open(pio)
    pio_write =bool(pio and verify and _pio_rd)
    print("Read via %s (%s); page program via %s" % ("PIO+DMA" if _pio_rd else "SoftSPI", _pio_why,
          "PIO+DMA" if pio_write else "SoftSPI"))

    # The SoC boots via QUAD I/O FAST READ (0xEB), which needs the flash's QE bit
    # set or every boot read returns garbage.  Set it as part of programming.
    flash_set_qe(spi, cs)

    size = os.stat(filename)[6]
    if base < 0:
        base += flash_size
    if base < 0 or base + size > flash_size:
        raise RuntimeError("image (%d B @ 0x%X) exceeds the %d MB flash" % (size, base, flash_size // _MB))
    print("Programming %s: %d B at 0x%06X" % (filename, size, base))

    omv = memoryview(old)
    try:
        import hashlib
        h = hashlib.sha256()
    except ImportError:
        h = None
    end = base + size
    n = {"same": 0, "prog": 0, "erase": 0, "be64": 0}
    t = {"usb": 0, "compare": 0, "erase": 0, "program": 0, "verify": 0}
    t_start = time.ticks_ms()

    with open(filename, "rb") as f:
        blk = base & ~(_BLOCK - 1)
        while blk < end:
            lo = max(base, blk) - blk                 # image span inside this block
            hi = min(end, blk + _BLOCK) - blk
            t0 = time.ticks_ms()
            for k in range(len(parts)):
                a, b = max(lo - k * _BLOCK_PART, 0), min(hi - k * _BLOCK_PART, _BLOCK_PART)
                if a >= b:
                    continue
                if f.readinto(pmv[k][a:b]) != b - a:
                    raise RuntimeError("short read from %s" % filename)
                if h:
                    h.update(pmv[k][a:b])
            t1 = time.ticks_ms()
            t["usb"] += time.ticks_diff(t1, t0)

            first, last = lo // _SECTOR, (hi - 1) // _SECTOR
            plan = {}
            for i in range(first, last + 1):
                s = i * _SECTOR
                _read_into(spi, cs, blk + s, old)
                if s < lo:                            # keep flash bytes outside the image
                    sec[i][:lo - s] = omv[:lo - s]
                if s + _SECTOR > hi:
                    sec[i][hi - s:] = omv[hi - s:]
                cur[:] = sec[i]
                if cur == old:
                    plan[i] = _S_SAME
                elif old == _BLANK_SECTOR:
                    plan[i] = _S_PROG
                else:
                    plan[i] = _S_ERASE
            t2 = time.ticks_ms()
            t["compare"] += time.ticks_diff(t2, t1)

            dirty = [i for i in plan if plan[i] != _S_SAME]
            full = len(plan) == _BLOCK // _SECTOR
            n_erase = sum(1 for i in dirty if plan[i] == _S_ERASE)
            n["erase"] += n_erase
            n["prog"] += len(dirty) - n_erase
            n["same"] += len(plan) - len(dirty)
            if full and n_erase >= _BLOCK_ERASE_MIN_SECTORS:
                _erase(spi, cs, _CMD_BE64, blk)
                n["be64"] += 1
                dirty = list(plan)                    # whole block blank: rewrite all
                for i in dirty:
                    plan[i] = _S_PROG
            t_erase = time.ticks_diff(time.ticks_ms(), t2)
            pio_blk = pio_write
            for i in dirty:
                a = blk + i * _SECTOR
                if plan[i] == _S_ERASE:
                    te = time.ticks_ms()
                    _erase(spi, cs, _CMD_SE, a)
                    t_erase += time.ticks_diff(time.ticks_ms(), te)
                cur[:] = sec[i]
                _program_sector(spi, cs, a, cur, pio_blk)
            t3 = time.ticks_ms()
            t["erase"] += t_erase
            t["program"] += time.ticks_diff(t3, t2) - t_erase

            if verify:
                for i in dirty:
                    _read_into(spi, cs, blk + i * _SECTOR, old)
                    cur[:] = sec[i]
                    if cur != old:
                        a = blk + i * _SECTOR
                        if not pio_blk:
                            raise RuntimeError("verify failed at 0x%06X" % a)
                        print("verify failed at 0x%06X after PIO program: SoftSPI from here" % a)
                        pio_write = False
                        _erase(spi, cs, _CMD_SE, a)
                        _program_sector(spi, cs, a, cur, pio=False)
                        _read_into(spi, cs, a, old)
                        if cur != old:
                            raise RuntimeError("verify failed at 0x%06X (SoftSPI retry)" % a)
                t["verify"] += time.ticks_diff(time.ticks_ms(), t3)

            blk += _BLOCK
            print("  %d / %d KB, %d sectors written" % ((min(blk, end) - base) // _KB,
                  (size + _KB - 1) // _KB, len(dirty)))

    ms = max(time.ticks_diff(time.ticks_ms(), t_start), 1)
    print("Sectors: %d same, %d program-only, %d erase+program, %d x 64 KB erase"
          % (n["same"], n["prog"], n["erase"], n["be64"]))
    print("Time %.1f s (%.1f KB/s): " % (ms / 1000, size / _KB * 1000 / ms)
          + "  ".join("%s %.1f" % (k, t[k] / 1000) for k in t))
    if h:
        print("Image sha256 " + "".join("%02x" % b for b in h.digest()))
    print("Verify OK (written sectors read back)" if verify else "Verify skipped")


_PROBE_BYTES = _BLOCK_PART   # bytes per probe measurement (heap-safe size)
_PROBE_SMALL = _PAGE   # old program_flash USB chunk


@_bus_scoped
def flash_speed_probe(filename):
    """Non-destructive speed breakdown: USB (mount) reads, SoftSPI/PIO read, SoftSPI write, per-page overhead."""
    def rate(label, nbytes, t0):
        us = max(time.ticks_diff(time.ticks_us(), t0), 1)
        print("%-28s %7.1f KB/s (%d B in %.1f ms)" % (label, nbytes / _KB * _US_PER_S / us, nbytes, us / _US_PER_MS))
        return us

    gc.collect()
    buf = bytearray(_PROBE_BYTES)             # big buffers first: heap fragments later
    soft = bytearray(_CMP_CHUNK)
    ref = bytearray(_CMP_CHUNK)
    spi, cs, _ = _flash_open()
    with open(filename, "rb") as f:
        t0 = time.ticks_us()
        got = 0
        while got < _PROBE_BYTES:
            got += len(f.read(_PROBE_SMALL))
        rate("USB read 256 B chunks", got, t0)
        t0 = time.ticks_us()
        rate("USB read %d KB readinto" % (_PROBE_BYTES // _KB), f.readinto(buf), t0)

    if _pio_rd:
        t0 = time.ticks_us()
        _pio_rd.read_into(cs, 0, buf)
        rate("PIO+DMA read", _PROBE_BYTES, t0)
    bmv = memoryview(buf)
    ok = True
    t0 = time.ticks_us()
    for off in range(0, _PROBE_BYTES, _CMP_CHUNK):
        _read_soft(spi, cs, off, soft)
        ref[:] = bmv[off:off + _CMP_CHUNK]
        ok = ok and soft == ref
    rate("SoftSPI read", _PROBE_BYTES, t0)
    if _pio_rd:
        print("PIO read matches SoftSPI:", ok)
    # MOSI is ignored during a READ data phase -> write throughput without touching the array.
    mv = memoryview(buf)
    t0 = time.ticks_us()
    cs(0)
    spi.write(bytes((_CMD_READ,) + _addr3(0)))
    for off in range(0, _PROBE_BYTES, _PAGE):
        spi.write(mv[off:off + _PAGE])
    cs(1)
    rate("SoftSPI write (pages)", _PROBE_BYTES, t0)
    # Per-page command overhead as in the old loop: WREN + tuple header + status poll.
    pages = _PROBE_BYTES // _PAGE
    t0 = time.ticks_ms()
    for _ in range(pages):
        _wren(spi, cs)
        _wait_wip(spi, cs)
    ms = time.ticks_diff(time.ticks_ms(), t0)
    _xfer(spi, cs, (_CMD_WRDI,))
    print("WREN+RDSR overhead/page       %.3f ms" % (ms / pages))


def boot_soc(freq=25_175_000, force=False):
    """Release the SoC: tri-state the flash bus, clocked reset, deassert reset.

    Releasing the shared flash pins BEFORE reset is essential so the SoC's XIP
    controller can drive the flash without contention from the RP2040.  The CPU
    runs only if the FETCH_ENABLE jumper is high (we don't drive GPIO3).
    Refuses to clock a SoC whose rail reads off (strap 0; also FETCH_ENABLE low): force=True.
    Always a full clocked reset (_RESET_HOLD_MS): a new mpremote session soft-resets the Pico,
    which stops the PWM that soc-on started.
    """
    _release_flash_bus()                                        # hand flash to SoC
    if not soc_rail(verbose=False):
        if not force:
            raise RuntimeError("SoC rail reads off (or FETCH_ENABLE jumper low): not booting; force=True overrides")
        print("WARNING: SoC rail reads off / FETCH_ENABLE low -- CPU will stay halted")
    pwm = _clock_reset_hold(freq)
    _release_reset(pwm)
    # The RP2040 PWM cannot hit arbitrary frequencies (e.g. 25.175 MHz lands
    # near 26 MHz); print what is ACTUALLY driven so the UART baud can be derived
    # from it rather than from the request.
    print("Flash bus released; project_clk requested %d Hz, PWM actual %d Hz"
          % (freq, pwm.freq()))


def run_doom(bitstream="bitstreams/doom_vga.bit", freq=25_175_000, mode=None, fetch=None):
    """Boot a freshly-flashed Doom: release the flash bus, then bring the SoC up
    while streaming the doom_vga bitstream into the fabric.

    FPGA_MODE and FETCH_ENABLE are set by board JUMPERS (the RP2040 reads them),
    so set the jumpers BEFORE running:
        FPGA_MODE    = 1 (high)  -- fabric is a peripheral; RP2040 feeds bitstream
        FETCH_ENABLE = 1 (high)  -- CPU runs (the FPGA-only flow leaves it low)
    This default only reads + warns; it does NOT drive those pins (a jumper may
    tie them to a rail).  If on your board the Pico is meant to drive them, pass
    mode=1, fetch=1 explicitly.

    Run after program_flash('doom-full.bin') (which leaves the SoC in reset).
    i_main waits on REG_FABRIC_CONFIG_BUSY, so the bitstream load here lets Doom
    proceed.  Watch the UART (uart_console) for the banner.
    """
    _release_flash_bus()    # RP2040 must stop driving FLASH_* before reset lifts
    if mode is None or fetch is None:
        m = machine.Pin(2, machine.Pin.IN).value()
        f = machine.Pin(3, machine.Pin.IN).value()
        print("jumper straps: FPGA_MODE=%d FETCH_ENABLE=%d" % (m, f))
        if m != 1:
            print("  WARNING: set the FPGA_MODE jumper HIGH (peripheral) for Doom")
        if f != 1:
            print("  WARNING: set the FETCH_ENABLE jumper HIGH so the CPU runs")
    upload_bitstream(bitstream, freq=freq, mode=mode, fetch=fetch)
    print("Doom booting (watch the UART: `make console`).")


def uart_console(baud=115200):
    """Bridge the SoC UART to this RP2040's USB REPL (no external adapter).

    SoC SER_TX -> RP2040 GPIO9 (UART1 RX); SoC SER_RX -> GPIO8 (UART1 TX).
    Prints whatever the SoC sends to stdout.  Ctrl-C to stop.

    NB the SoC's actual baud = project_clk / ((prescaler+1) * 8), where the
    firmware computes prescaler from F_CPU=50 MHz.  run_doom() feeds project_clk
    = 25.175 MHz, so unless F_CPU is corrected in greyhound_v1.h the wire rate is
    ~half of 115200 -- try baud=57600 (or 28800) if 115200 is garbage.
    """
    import sys
    uart = machine.UART(1, baudrate=baud, bits=8, parity=None, stop=1,
                        tx=machine.Pin(8), rx=machine.Pin(9), timeout=0)
    print("SoC UART on GPIO9 @ %d baud (Ctrl-C to stop)..." % baud)
    while True:
        n = uart.any()
        if n:
            sys.stdout.write(uart.read(n).decode("latin1"))
        else:
            time.sleep_ms(2)


def boot_console(freq=1_000_000, baud=57_600, hold_wp_hold=False):
    """Release the SoC while ALREADY listening, then stream the UART forever.

    For one-shot firmware (hello_world prints its banner once at boot; Doom prints
    a banner before the fabric wait), the two-step `boot` then `console` flow
    MISSES the banner -- the UART has no host buffer and console attaches ms too
    late.  This attaches UART1 RX FIRST, then deasserts reset, so the banner lands
    in the RX buffer and is printed.  No bitstream is loaded (use for hello_world,
    or Doom's pre-fabric banner).  Ctrl-C to stop.

    hold_wp_hold=True drives WP#(GPIO14)/HOLD#(GPIO15) HIGH during boot, for boards
    without pull-ups where a floating-low /HOLD freezes the flash and corrupts XIP
    reads.  SAFE ONLY for single-bit XIP (cmd 0x03); contends if the SoC uses quad
    XIP (0xEB) -- see boot_probe.
    """
    import sys
    _release_flash_bus()                      # SoC owns the flash for XIP boot
    if hold_wp_hold:
        machine.Pin(14, machine.Pin.OUT, value=1)   # WP#  high
        machine.Pin(15, machine.Pin.OUT, value=1)   # HOLD# high
    clk = machine.PWM(machine.Pin(0), freq=freq, duty_u16=32768)
    print("project_clk: requested %d Hz, PWM actual %d Hz" % (freq, clk.freq()))
    if machine.Pin(3, machine.Pin.IN).value() != 1:
        print("WARNING: FETCH_ENABLE jumper is low -- CPU will stay halted")
    rst  = machine.Pin(1, machine.Pin.OUT, value=0)   # hold in reset
    uart = machine.UART(1, baudrate=baud, bits=8, parity=None, stop=1,
                        tx=machine.Pin(8), rx=machine.Pin(9), timeout=0)
    time.sleep_ms(5)
    _release_reset(clk)                       # release AFTER the UART is listening
    print("SoC released; streaming UART @ %d baud (Ctrl-C to stop)..." % baud)
    while True:
        n = uart.any()
        if n:
            sys.stdout.write(uart.read(n).decode("latin1"))
        else:
            time.sleep_ms(2)


def boot_probe(freq=1_000_000, window_ms=400, hold_wp_hold=False):
    """Diagnose a silent boot WITHOUT an external analyzer: after reset releases,
    is the SoC actually FETCHING from flash, and does its run-state change?

    The SoC's XIP controller drives FLASH_SCK/CS# whenever it fetches.  The RP2040
    tri-states those pins at hand-over, so reading them back tells us whether the
    SoC is driving them -- i.e. whether the CPU is alive and fetching.  Also
    samples the FETCH_ENABLE/FPGA_MODE straps, core_sleep (GPIO17) and config_busy
    (GPIO16), and the WP#/HOLD# idle levels.

    hold_wp_hold=True drives WP#(GPIO14)/HOLD#(GPIO15) HIGH during boot -- a test
    for boards lacking pull-ups, where a floating-low /HOLD freezes the flash so
    XIP reads never return.  SAFE ONLY for single-bit XIP (cmd 0x03): if the SoC
    uses QUAD XIP (0xEB) it drives IO2/IO3 and this contends -- leave it False
    unless the analyzer shows single-bit reads.
    """
    fetch = machine.Pin(3, machine.Pin.IN).value()
    mode  = machine.Pin(2, machine.Pin.IN).value()

    # Hand the flash bus to the SoC: tri-state CLK/CS/IO0/IO1.
    for gp in (10, 11, 12, 13):
        machine.Pin(gp, machine.Pin.IN)
    if hold_wp_hold:
        wp   = machine.Pin(14, machine.Pin.OUT, value=1)
        hold = machine.Pin(15, machine.Pin.OUT, value=1)
    else:
        wp   = machine.Pin(14, machine.Pin.IN)
        hold = machine.Pin(15, machine.Pin.IN)
    _flash_hold[:] = [p for p in _flash_hold if not isinstance(p, machine.SoftSPI)]

    clk   = machine.PWM(machine.Pin(0), freq=freq, duty_u16=32768)
    sck   = machine.Pin(10, machine.Pin.IN)
    csn   = machine.Pin(11, machine.Pin.IN)
    busy  = machine.Pin(16, machine.Pin.IN)
    sleep = machine.Pin(17, machine.Pin.IN)

    # SCK at 25 MHz is far faster than the RP2040 can service IRQs, so these
    # counters UNDERcount -- but nonzero vs zero is all we need (fetch detector).
    cnt = {"sck": 0, "cs": 0}
    sck.irq(lambda t: cnt.__setitem__("sck", cnt["sck"] + 1),
            trigger=machine.Pin.IRQ_RISING | machine.Pin.IRQ_FALLING)
    csn.irq(lambda t: cnt.__setitem__("cs", cnt["cs"] + 1),
            trigger=machine.Pin.IRQ_FALLING)

    rst = machine.Pin(1, machine.Pin.OUT, value=0)   # hold in reset
    time.sleep_ms(5)
    print("project_clk PWM actual %d Hz; releasing reset..." % clk.freq())
    _release_reset(clk)                              # release -> SoC should fetch

    sleep_seen = 0
    t0 = time.ticks_ms()
    while time.ticks_diff(time.ticks_ms(), t0) < window_ms:
        if sleep.value():
            sleep_seen = 1
    sck.irq(handler=None)
    csn.irq(handler=None)

    print("straps:    FETCH_ENABLE(GPIO3)=%d  FPGA_MODE(GPIO2)=%d" % (fetch, mode))
    print("flash bus: SCK edges=%d  CS# falls=%d  (idle: CS#=%d WP#=%d HOLD#=%d)"
          % (cnt["sck"], cnt["cs"], csn.value(), wp.value(), hold.value()))
    print("CPU state: core_sleep went high=%d  config_busy=%d" % (sleep_seen, busy.value()))

    if fetch != 1:
        print("=> FETCH_ENABLE is LOW -> CPU halted. Set the jumper HIGH.")
    elif cnt["sck"] == 0 and cnt["cs"] == 0:
        print("=> SoC is NOT driving the flash clock -> not fetching. Check, in order:")
        print("   1) SoC IO+CORE power jumpers RESTORED after flashing?")
        print("   2) project_clk present on GPIO0 (scope it)?")
        print("   3) reset (GPIO1) actually HIGH?  4) FETCH_ENABLE truly reaching the SoC?")
    elif sleep_seen:
        print("=> SoC fetched, then core_sleep went HIGH -> CPU hit WFI/sleep (likely an")
        print("   early trap/exception loop). Boot chain runs; firmware faults before UART.")
    else:
        print("=> SoC IS reading flash (XIP fetch alive) -> UART silence is POST-fetch:")
        print("   crash before UART init, wrong UART pad mux, or baud. Scope the flash read;")
        print("   if reads start but stall with HOLD#=0, retry boot_probe(hold_wp_hold=True).")


def uart_scan_all(freq=25_175_000, settle_ms=200, sample_ms=40):
    """Hunt the UART TX stream across EVERY readable Pico GPIO, not just 8/9.

    Run the streaming uart_blink ('U'=0x55 forever) firmware first.  If the SoC's
    ser_tx is wired to a different Pico pin than we assume, the ~57600 square wave
    shows up here.  Boots with NO bitstream (hello_world needs no fabric).

    Drives only clk(0)/rst(1); every other pin is a high-Z input.  After boot +
    cache settle, each pin is sampled in turn: idle level, edge count, min pulse.
    A pin with sustained edges and a ~10-30us pulse = the UART (baud=1e6/pulse).
    Flash pins 10-15 burst at boot then idle, so a LATE sample rejects them.
    """
    fetch = machine.Pin(3, machine.Pin.IN).value()
    mode  = machine.Pin(2, machine.Pin.IN).value()
    _release_flash_bus()                       # SoC owns the flash for XIP boot

    clk = machine.PWM(machine.Pin(0), freq=freq, duty_u16=32768)
    rst = machine.Pin(1, machine.Pin.OUT, value=0)
    time.sleep_ms(5)
    print("project_clk PWM actual %d Hz; releasing reset, streaming 'U'..." % clk.freq())
    _release_reset(clk)
    time.sleep_ms(settle_ms)                    # let boot + XIP cache settle

    scan = [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17]
    print("straps: FETCH_ENABLE(GPIO3)=%d FPGA_MODE(GPIO2)=%d" % (fetch, mode))
    print("scanning all pins for a sustained ~57600 stream:")
    hits = []
    for gp in scan:
        p = machine.Pin(gp, machine.Pin.IN)
        idle = p.value()
        cnt = {"n": 0}
        p.irq(lambda t: cnt.__setitem__("n", cnt["n"] + 1),
              trigger=machine.Pin.IRQ_RISING | machine.Pin.IRQ_FALLING)
        time.sleep_ms(sample_ms)
        p.irq(handler=None)
        mn = 1 << 30
        for lv in (0, 1):
            d = machine.time_pulse_us(p, lv, 3000)
            if 0 < d < mn:
                mn = d
        ps = ("%dus" % mn) if mn < (1 << 30) else "-"
        tag = ""
        # Sustained edges + a UART-plausible bit width (5..200us) = candidate.
        if cnt["n"] > 5 and 5 <= mn <= 200:
            tag = "  <- UART? ~%d baud" % (1_000_000 // mn)
            hits.append(gp)
        print("  GPIO%-2d: idle=%d edges=%d minpulse=%s%s" % (gp, idle, cnt["n"], ps, tag))

    if not hits:
        print("=> NO sustained stream on ANY pin -> ser_tx not reaching the Pico: the")
        print("   die's TX pad/bond or the pad->header wire, NOT a pin-map error. Defer")
        print("   UART (firmware path already proven); bring up the VGA/fabric channel.")
    elif hits == [9]:
        print("=> Stream on GPIO9 as expected -> mapping is right; revisit baud/scope.")
    else:
        print("=> Stream found on GPIO%s, not (only) 9 -> PIN-MAP error: listen there."
              % "/".join(str(h) for h in hits))


def fetch_heartbeat(freq=25_175_000, windows=6, window_ms=300):
    """DYNAMIC liveness check, no UART / no fabric: is the SoC re-fetching from
    flash right now, over and over?

    Run the fetch_beat firmware first (firmware/hello_world: `make fetch-beat`
    then `make flash-fetch-beat`).  Its loop body is many times the 256 B XIP
    cache, so a LIVE, looping CPU re-reads instructions from flash on every
    loop-back -> FLASH_SCK keeps TOGGLING window after window.  A moving signal
    across every window is a CPU executing our code in real time -- something a
    static end-state (core_sleep latched, one colour latched) can never show.

    Pair with the contrast build (`make fetch-beat EXTRA_CFLAGS=-DCACHED_LOOP`):
    that 1-instruction loop fits the cache, so after the first window SCK goes
    idle.  Same chip, different code -> different signal = the beat is the CPU,
    not a free-running boot artefact.

    NB we do NOT count edges with a pin IRQ: at ~12 MHz the continuous flash
    clock floods the RP2040 with interrupts and starves MicroPython (looks like a
    hang).  Instead each window does a non-IRQ toggle test -- time_pulse_us()
    returns a width when the line is transitioning and times out when it is stuck
    -- plus a level-sampling magnitude.  Both are flood-proof.

    Drives only clk(0)/rst(1); flash bus is handed to the SoC for XIP boot.
    """
    PULSE_TIMEOUT_US = 2000                     # > one cache-line burst gap
    fetch = machine.Pin(3, machine.Pin.IN).value()
    mode  = machine.Pin(2, machine.Pin.IN).value()
    _release_flash_bus()                       # SoC owns the flash for XIP boot

    clk   = machine.PWM(machine.Pin(0), freq=freq, duty_u16=32768)
    sck   = machine.Pin(10, machine.Pin.IN)
    sleep = machine.Pin(17, machine.Pin.IN)

    rst = machine.Pin(1, machine.Pin.OUT, value=0)
    time.sleep_ms(5)
    print("project_clk PWM actual %d Hz; releasing reset..." % clk.freq())
    _release_reset(clk)

    print("straps: FETCH_ENABLE(GPIO3)=%d FPGA_MODE(GPIO2)=%d" % (fetch, mode))
    print("probing FLASH_SCK over %d windows (toggling=fetching, stuck=idle/dead):"
          % windows)
    toggles = []
    for w in range(windows):
        # Definitive toggle test: a transition to each level within the timeout
        # means the line is moving; -1/-2 (timeout) means it is stuck.
        hi = machine.time_pulse_us(sck, 1, PULSE_TIMEOUT_US)
        lo = machine.time_pulse_us(sck, 0, PULSE_TIMEOUT_US)
        toggling = hi >= 0 and lo >= 0
        # Magnitude + sleep watch over the rest of the window (plain reads, no IRQ).
        highs = n = slept = 0
        t0 = time.ticks_ms()
        while time.ticks_diff(time.ticks_ms(), t0) < window_ms:
            highs += sck.value()
            if sleep.value():
                slept = 1
            n += 1
        frac = (100 * highs // n) if n else 0
        toggles.append(toggling)
        print("  window %d: toggling=%s  high=%2d%% of %d reads  core_sleep_seen=%d"
              % (w, "YES" if toggling else "no ", frac, n, slept))

    if fetch != 1:
        print("=> FETCH_ENABLE is LOW -> CPU halted. Set the jumper HIGH.")
        return toggles
    # "Alive" = the LATER windows (past the one-time cache fill) still toggle.
    tail = toggles[1:] or toggles
    if not any(toggles):
        print("=> SCK never toggled -> SoC not fetching at all (power jumpers"
              " restored? clk on GPIO0? reset HIGH? FETCH_ENABLE reaching SoC?).")
    elif all(tail):
        print("=> SUSTAINED toggling across every window -> the CPU is LOOPING")
        print("   through the cache-busting body and re-reading flash live = a")
        print("   DYNAMIC, definitive 'SoC is running our code right now' signal.")
        print("   Sanity-check it: reflash -DCACHED_LOOP -> tail windows go idle.")
    else:
        print("=> SCK toggled then went IDLE (window0 only) -> CPU fetched the loop")
        print("   once into cache then ran cached (expected for -DCACHED_LOOP) or")
        print("   wedged/slept. Check core_sleep above to tell those apart.")
    return toggles


def vga_probe(bitstream="bitstreams/dbgcolor_bus.bit", freq=25_175_000, window_ms=3000):
    """Stream the bitstream + boot like run_doom, then watch config_busy(GPIO16) +
    core_sleep(GPIO17) for window_ms.  Pair with the self-checking vga_dbg builds
    (ONESHOT / MULTI: wfi only if every write read back correctly).
    window_ms must outlast the firmware's path to wfi (a 400 ms window once
    misreported a delay loop as a bus wedge).
      CONFIG_BUSY=1    -> fabric config NOT done. Check FPGA_MODE=1 + bitstream.
      busy=0 + sleep=1 -> PASS: stores retired and read back correctly.
      busy=0 + sleep=0 -> FAIL: bus wedged, read-back mismatch, or trapped.
    """
    _release_flash_bus()
    upload_bitstream(bitstream, freq=freq, mode=None, fetch=None)
    busy  = machine.Pin(16, machine.Pin.IN)
    sleep = machine.Pin(17, machine.Pin.IN)
    seen = 0
    t0 = time.ticks_ms()
    while time.ticks_diff(time.ticks_ms(), t0) < window_ms:
        if sleep.value():
            seen = 1
    print("vga_probe: config_busy=%d  core_sleep went high=%d" % (busy.value(), seen))
    if busy.value():
        print("=> CONFIG_BUSY HIGH -> bitstream/fabric config NOT done -> CPU spins on")
        print("   the wait, never writes. Check the FPGA_MODE=1 jumper + bitstream load.")
    elif seen:
        print("=> PASS: config done, CPU reached wfi (self-checking builds: all")
        print("   fabric writes retired and read back correctly).")
    else:
        print("=> FAIL: config done but no wfi within %d ms -> fabric store wedged," % window_ms)
        print("   read-back mismatch (CPU spins), or trap. Screen colour tells which.")


_PIN_FPGA_MODE    = 2
_PIN_CONFIG_BUSY  = 16
_PIN_CORE_SLEEP   = 17
_FPGA_MODE_PERIPH = 1                      # strap: SoC bitstream receiver listens on GPIO5-7
_FPGA_OUT_IDLE    = (1, 0, 0)              # cs_n high, sclk low, mosi low (order of _PIN_FPGA_OUT)


def fw_probe(freq=25_175_000, window_ms=5000):
    """Boot firmware that loads its own bitstream (CPU -> REG_BITSTREAM, e.g. the
    designer's prebuilt board/firmware demos); no Pico bitstream.  Watch
    config_busy + core_sleep for window_ms.
    With FPGA_MODE=1 the SoC's bitstream receiver listens on GPIO5-7: park them
    idle first so floating lines can't feed it (with FPGA_MODE=0 the SoC drives them).
      config_busy rose -> CPU booted and started writing its bitstream.
      core_sleep       -> firmware reached wfi (the VGA demos loop forever: expect 0).
    Also watches the J4 rail through the FETCH_ENABLE strap (soc_rail's pull-down divider,
    strap stays high while the rail is up): any 0 = a supply dropout during the boot window.
    """
    mode = machine.Pin(_PIN_FPGA_MODE, machine.Pin.IN).value()
    if mode == _FPGA_MODE_PERIPH:
        for gp, level in zip(_PIN_FPGA_OUT, _FPGA_OUT_IDLE):
            machine.Pin(gp, machine.Pin.OUT, value=level)
    busy  = machine.Pin(_PIN_CONFIG_BUSY, machine.Pin.IN)
    sleep = machine.Pin(_PIN_CORE_SLEEP, machine.Pin.IN)
    rises = [0]

    def _count(_):
        rises[0] += 1

    busy.irq(trigger=machine.Pin.IRQ_RISING, handler=_count)
    boot_soc(freq)
    strap = machine.Pin(_PIN_FETCH_EN, machine.Pin.IN, machine.Pin.PULL_DOWN)
    seen = 0
    samples = zeros = dips = 0
    first0 = None
    last = 1
    t0 = time.ticks_ms()
    while True:
        dt = time.ticks_diff(time.ticks_ms(), t0)
        if dt >= window_ms:
            break
        if sleep.value():
            seen = 1
        level = strap.value()
        samples += 1
        if not level:
            zeros += 1
            dips += last
            if first0 is None:
                first0 = dt
        last = level
    machine.Pin(_PIN_FETCH_EN, machine.Pin.IN)
    busy.irq(handler=None)
    print("fw_probe: FPGA_MODE=%d  config_busy rises=%d now=%d  core_sleep went high=%d"
          % (mode, rises[0], busy.value(), seen))
    print("strap watch: 0 in %d/%d samples, %d dips, first 0 at %s ms"
          % (zeros, samples, dips, "-" if first0 is None else first0))
    if zeros:
        print("=> SoC SUPPLY DROPOUT during the boot window (relay / supply, not the SoC).")
    if not rises[0]:
        print("=> no config activity: CPU never started its bitstream load (FETCH_ENABLE?")
        print("   flash image? boot?). Screen verdict is meaningless; run the step-0 control.")
    elif busy.value():
        print("=> bitstream load started but config still busy: load stalled.")
    else:
        print("=> CPU booted and loaded its bitstream; the screen shows whether CPU_IF")
        print("   writes land.")


_SYS_PER_SOC_CLK = 4                       # clk_sys = 4 x project_clk: exact PWM, 50% duty (2 above 55 MHz)
_EXACT_CLK_MIN_HZ = 30_000_000             # boot_soc: exact clk_sys from here up
_SYS_HZ_DEFAULT  = 125_000_000             # MicroPython rp2 default clk_sys
_SYS_HZ_MAX      = 220_000_000             # highest RP2040 overclock the sweep uses
_US_PER_MS       = 1000
_US_PER_S        = 1_000_000
_HZ_PER_MHZ      = 1_000_000


def clock_sweep(freqs, window_ms=20000, sys_per_clk=_SYS_PER_SOC_CLK, stop_on_fail=False,
                pass_wfi=True):
    """Boot the flashed self-checking image (psram_test_clk) once per project_clk in
    freqs.  clk_sys = 4 x freq so the PWM is exact.  The image loads its fabric
    bitstream only after the CPU/PSRAM part passed, then checks fabric SRAM:
      config_busy rose -> CPU/flash/PSRAM ok;  wfi -> fabric read-back ok too.
    Prints time to wfi and cycles = time x freq (equal across points when the
    clock really is freq).  stop_on_fail: end at the first CPU/PSRAM failure.
    pass_wfi=False (Doom with its boot self-test): fabric ok = still running (no wfi)
    at the end of the window.  Ends quiesced at the default clk_sys."""
    if machine.Pin(_PIN_FPGA_MODE, machine.Pin.IN).value() == _FPGA_MODE_PERIPH:
        for gp, level in zip(_PIN_FPGA_OUT, _FPGA_OUT_IDLE):
            machine.Pin(gp, machine.Pin.OUT, value=level)
    sleep = machine.Pin(_PIN_CORE_SLEEP, machine.Pin.IN)
    busy = machine.Pin(_PIN_CONFIG_BUSY, machine.Pin.IN)
    reset_n = machine.Pin(_PIN_RESET_N, machine.Pin.OUT, value=0)
    rises = [0]

    def _count(_):
        rises[0] += 1

    busy.irq(trigger=machine.Pin.IRQ_RISING, handler=_count)
    results = []
    try:
        for f in freqs:
            sys_hz = sys_per_clk * f
            reset_n(0)
            try:
                if sys_hz > _SYS_HZ_MAX:
                    raise ValueError("above %d" % _SYS_HZ_MAX)
                machine.freq(sys_hz)
            except ValueError as e:
                print("%5.1f MHz: skipped (clk_sys %d: %s)" % (f / _HZ_PER_MHZ, sys_hz, e))
                continue
            _release_flash_bus()
            pwm = machine.PWM(machine.Pin(_PIN_CLK), freq=f, duty_u16=_CLK_DUTY_HALF)
            _flash_hold[:] = [pwm]
            time.sleep_ms(_RESET_HOLD_MS)
            rises[0] = 0
            t0 = time.ticks_us()
            _release_reset(pwm)
            ok = False
            while time.ticks_diff(time.ticks_us(), t0) < window_ms * _US_PER_MS:
                if sleep.value():
                    ok = True
                    break
            us = time.ticks_diff(time.ticks_us(), t0)
            if not pass_wfi:
                ok = not ok
            mcycles = us * pwm.freq() / (_US_PER_MS * _US_PER_MS) / _HZ_PER_MHZ
            cpu_ok = rises[0] > 0
            print("%5.1f MHz (PWM %d Hz): cpu/psram %s  fabric %s  %7.3f s  %8.2f Mcycles  config_busy end=%d"
                  % (f / _HZ_PER_MHZ, pwm.freq(), "ok  " if cpu_ok else "FAIL",
                     ("ok  " if ok else "FAIL") if cpu_ok else "-   ",
                     us / (_US_PER_MS * _US_PER_MS), mcycles if ok else 0, busy.value()))
            results.append((f, pwm.freq(), cpu_ok, ok, us))
            if stop_on_fail and not cpu_ok:
                break
    finally:
        busy.irq(handler=None)
        soc_quiesce()
        machine.freq(_SYS_HZ_DEFAULT)
    return results


_SWITCH_SYS_HZ = 200_000_000   # clk_sys for clock_switch_test: 25/33.3/40/50 MHz are exact divisors
_PHASE_SWITCH_MS = 300         # after config_busy falls: inside the CLK_PHASE_SETTLE spin


def clock_switch_test(f_cfg, f_runs, sys_hz=_SWITCH_SYS_HZ, window_ms=20000, f_read=None,
                      phase_ms=_PHASE_SWITCH_MS):
    """Separate bitstream load from fabric operation: boot psram_test_clk built with
    CLK_SETTLE (spin between fb_load and fb_selftest), load at f_cfg, and when
    config_busy falls retune the PWM (TOP/CC are double-buffered; the divider stays,
    so no glitch) to each f_run before the self-test.  f_read (image built with
    CLK_PHASE_SETTLE too): switch again phase_ms later, between the self-test's
    write and read loops, so writes run at f_run and reads at f_read.  PASS = wfi."""
    if machine.Pin(_PIN_FPGA_MODE, machine.Pin.IN).value() == _FPGA_MODE_PERIPH:
        for gp, level in zip(_PIN_FPGA_OUT, _FPGA_OUT_IDLE):
            machine.Pin(gp, machine.Pin.OUT, value=level)
    sleep = machine.Pin(_PIN_CORE_SLEEP, machine.Pin.IN)
    busy = machine.Pin(_PIN_CONFIG_BUSY, machine.Pin.IN)
    reset_n = machine.Pin(_PIN_RESET_N, machine.Pin.OUT, value=0)
    window_us = window_ms * _US_PER_MS
    results = []

    def _wait(pin, level, t0):
        while time.ticks_diff(time.ticks_us(), t0) < window_us:
            if pin.value() == level:
                return True
        return False

    try:
        machine.freq(sys_hz)
        for f_run in f_runs:
            reset_n(0)
            _release_flash_bus()
            pwm = machine.PWM(machine.Pin(_PIN_CLK), freq=f_cfg, duty_u16=_CLK_DUTY_HALF)
            _flash_hold[:] = [pwm]
            cfg_hz = pwm.freq()
            time.sleep_ms(_RESET_HOLD_MS)
            t0 = time.ticks_us()
            _release_reset(pwm)
            cfg_ok = _wait(busy, 1, t0) and _wait(busy, 0, t0)
            ok = False
            run_hz = 0
            read_hz = 0
            if cfg_ok:
                pwm.freq(f_run)
                pwm.duty_u16(_CLK_DUTY_HALF)
                run_hz = pwm.freq()
                if f_read:
                    time.sleep_ms(phase_ms)
                    pwm.freq(f_read)
                    pwm.duty_u16(_CLK_DUTY_HALF)
                    read_hz = pwm.freq()
                ok = _wait(sleep, 1, t0)
            print("load %5.1f MHz -> write %5.1f MHz%s: config %s  fabric %s"
                  % (cfg_hz / _HZ_PER_MHZ, run_hz / _HZ_PER_MHZ,
                     " -> read %5.1f MHz" % (read_hz / _HZ_PER_MHZ) if f_read else "",
                     "ok  " if cfg_ok else "FAIL", ("ok  " if ok else "FAIL") if cfg_ok else "-"))
            results.append((cfg_hz, run_hz, cfg_ok, ok))
    finally:
        soc_quiesce()
        machine.freq(_SYS_HZ_DEFAULT)
    return results


def write_firmware(flash, firmware):
    with open(firmware, 'br') as f:
        data = f.read(256) # Read 1 page
        data_addr = 0

        while data:
            if len(data) < 256:
                firmware_data = data + b'\xFF'*(256-len(data))
            else:
                firmware_data = data

            flash._write(firmware_data, data_addr)
            data = f.read(256)
            data_addr += 256

def verify_firmware(flash, firmware):    
    with open(firmware, 'br') as f:
        data = f.read(256) # Read 1 page
        data_addr = 0

        while data:
            if len(data) < 256:
                firmware_data = data + b'\xFF'*(256-len(data))
            else:
                firmware_data = data

            firmware_read = bytearray(256)
            flash._read(firmware_read, data_addr)

            data = f.read(256)
            data_addr += 256
            assert(firmware_data == firmware_read)

def format_flash():
    soc_quiesce()   # reset low, clock stopped, nothing driven high

    input("Power down Greyhound by removing the power jumpers. Then press Enter to continue...")

    # FLASH: FLASH_CLK (10) -> SCLK, FLASH_CS_N (11) -> SCS_N, IO0 (12)-> MOSI, IO1 (13)-> MISO
    flash_sclk = machine.Pin(10, machine.Pin.OUT)
    flash_cs_n = machine.Pin(11, machine.Pin.OUT)
    flash_mosi = machine.Pin(12, machine.Pin.OUT)
    flash_miso = machine.Pin(13, machine.Pin.IN)

    fpga_spi = machine.SoftSPI(
        mosi=flash_mosi,
        sck=flash_sclk,
        miso=flash_miso,
        polarity=0,
        phase=1,
        baudrate=1_000_000, # Let's try 1 MBaud/s
        bits=8,
        firstbit=machine.SPI.MSB,
    )

    flash = W25QFlash(spi=fpga_spi, cs=flash_cs_n, baud=10_000_000, software_reset=True)

    print(f"Erase flash")
    flash.format()
    fpga_spi.deinit()
    flash_sclk.init(machine.Pin.IN)
    flash_cs_n.init(machine.Pin.IN)
    flash_mosi.init(machine.Pin.IN)
    print(f"Done. Greyhound can now be powered up again.")

def upload_firmware(firmware:str, freq=25_175_000):
    """Legacy manual-jumper flow (program_flash + soc-off/soc-on replace it)."""
    print(f"freq: {machine.freq()}")
    soc_quiesce()   # reset low, clock stopped, nothing driven high

    # Wait for power jumpers removed
    input("Power down Greyhound by removing the power jumpers. Then press Enter to continue...")

    # FLASH: FLASH_CLK (10) -> SCLK, FLASH_CS_N (11) -> SCS_N, IO0 (12)-> MOSI, IO1 (13)-> MISO
    flash_sclk = machine.Pin(10, machine.Pin.OUT)
    flash_cs_n = machine.Pin(11, machine.Pin.OUT)
    flash_mosi = machine.Pin(12, machine.Pin.OUT)
    flash_miso = machine.Pin(13, machine.Pin.IN)

    fpga_spi = machine.SoftSPI(
        mosi=flash_mosi,
        sck=flash_sclk,
        miso=flash_miso,
        polarity=0,
        phase=1,
        baudrate=115200,
        bits=8,
        firstbit=machine.SPI.MSB,
    )

    flash = W25QFlash(spi=fpga_spi, cs=flash_cs_n, baud=10_000_000, software_reset=True)

    print(f"Erase flash")
    flash.format()

    print(f"Write firmware")
    write_firmware(flash, firmware)

    print(f"Verify Integrity")
    verify_firmware(flash, firmware)

    print(f"Deassert SPI")
    fpga_spi.deinit()
    flash_sclk.init(machine.Pin.IN)
    flash_cs_n.init(machine.Pin.IN)
    flash_mosi.init(machine.Pin.IN)

    # Wait for power jumpers enabled
    input("Firmware upload complete. Power up Greyhound by inserting the power jumpers. Then press Enter to continue...")
    run_firmware(freq)


def run_firmware(freq=25_175_000):
    """Pico main.py entry (safe auto-boot): run the flashed firmware only if the SoC is powered.
    Pins go to the safe state first: while the Pico boots, RESET floats near mid-rail
    (main-board R8 pull-up vs breakout R6 pull-down).  Rail off: no boot, pins stay quiesced
    (high-Z, reset + clock LOW), not parked LOW: the strap also reads 0 with the FETCH_ENABLE
    jumper low on a powered SoC, and LOW against its flash CLK/CS pads would contend.
    Rail on: boot_soc (clocked reset, stopped-clock release)."""
    print(f"machine freq: {machine.freq()}")
    soc_quiesce()
    if not soc_rail():
        print("SoC rail off (or FETCH_ENABLE jumper low): no boot, pins quiesced")
        return
    boot_soc(freq)
    print(f"Greyhound reset deasserted.")
