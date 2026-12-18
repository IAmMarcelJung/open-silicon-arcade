# Pico main.py: runs at Pico power-up / hard reset (USB plug, mpremote reset, `make pico-main`),
# not on mpremote raw-REPL soft resets.  Safe auto-boot (standalone use): run_firmware quiesces
# the Pico pins, checks the SoC rail (off: no boot, pins left safe), then clocked reset and a
# stopped-clock reset release.  Install: make push-main.
import machine

# Board default images are built and gated for exactly 25.000 MHz (F_CPU 25000000).
SOC_CLK_HZ = 25_000_000
PIN_CLK = 0
PIN_RESET_N = 1

try:
    from utils import run_firmware
except Exception as e:      # utils missing or broken: minimal safe state, no boot
    machine.Pin(PIN_RESET_N, machine.Pin.OUT, value=0)
    machine.Pin(PIN_CLK, machine.Pin.OUT, value=0)
    print("main.py: utils unavailable (%r): reset + clock LOW only" % (e,))
else:
    run_firmware(SOC_CLK_HZ)
