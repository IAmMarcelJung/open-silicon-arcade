# pico.mk — RP2040 (Pico) flash / boot / UART plumbing shared by the greyhound
# firmware Makefiles.  The RP2040 programs the SoC's boot flash over the shared
# QSPI bus and bridges the SoC UART to its USB REPL (see board/utils.py).
#
# Modified for open-silicon-arcade: only build/flash/boot/play targets are kept
# (the bench, camera and clock-sweep targets of greyhound-ihp-v1 are dropped);
# board helpers come from ./board, config.mk from this directory.
#
# Bench prerequisite for flashing: cut the SoC IO+CORE supplies (breakout J4/J5)
# so the SoC flash pads go high-Z (the flash chip stays powered) and the RP2040
# owns the bus.  Restore them before `boot` / `run` so the SoC can XIP-boot.
# By hand (pull/refit the jumpers, `make soc-quiesce` first) or via the USB relay:
# `make soc-off` / `soc-on`.
#
# Includers set/override: PICO, F_CPU, FLASH_FILE, BAUD.  Include this
# AFTER the includer's own `all:` target so the default goal is not stolen.

# before any include: MAKEFILE_LIST ends with this file here
PICO_MK_DIR := $(dir $(lastword $(MAKEFILE_LIST)))
PICO    ?= mpremote
BOARD_UTILS ?= $(PICO_MK_DIR)board/utils.py
# imported by utils.py
BOARD_WINBOND ?= $(PICO_MK_DIR)board/winbond.py

# utils.py goes onto the Pico precompiled: compiling it on the Pico fragments
# the heap so far that program_flash's buffers no longer fit.
# mpy-cross (pip install mpy-cross) must emit the Pico's .mpy version.
MPY_CROSS  ?= mpy-cross
# .mpy format of MicroPython 1.23 .. 1.29; arch = RP2040
MPY_VER    ?= 6.3
MPY_ARCH   ?= armv6m
PICO_BUILD ?= .pico
BOARD_UTILS_MPY = $(PICO_BUILD)/utils.mpy
# A leftover :utils.py would shadow utils.mpy, so push-utils deletes it.
PICO_DROP_PY = import os; 'utils.py' in os.listdir() and os.remove('utils.py')

# SoC clock + console baud from config.mk (same values the firmware is built for).
include $(PICO_MK_DIR)config.mk

# Raw image programmed at flash base 0 by `flash-img`.  Must live in the
# includer's directory (mpremote mounts the current dir).
FLASH_FILE ?=

BAUD ?= $(BAUDRATE)

# Relay replacing the IO/CORE power jumpers (wiring in the script header).
SOC_POWER ?= $(PICO_MK_DIR)board/soc_power.sh

.PHONY: pad-mode flash-img push-utils flash-reset boot boot-console console fw-probe
.PHONY: soc-off soc-on soc-status soc-quiesce pico-main push-main

# Cut the SoC supplies for flashing: soc_power.sh quiesces the Pico's SoC-facing pins
# and switches the relay; then confirm the FETCH_ENABLE strap line went dead
# (= SoC unpowered) and park reset + flash/FPGA bus LOW for the off period.
soc-off: push-utils
	PICO="$(PICO)" $(SOC_POWER) off
	$(PICO) exec "import sys; sys.modules.pop('utils', None); from utils import soc_power_check; soc_power_check(False)"

# Restore the SoC supplies (soc_power.sh: min off time, Pico pins quiesced = parked bus
# released, then the relay), confirm the strap line is live (= SoC powered), run a
# clocked reset.  Leaves the SoC in reset for `boot` / `run` / `*-probe` (boot_soc
# repeats the clocked reset: a new mpremote session stops the clock).
soc-on: push-utils
	PICO="$(PICO)" $(SOC_POWER) on
	$(PICO) exec "import sys; sys.modules.pop('utils', None); from utils import soc_power_check; soc_power_check(True, freq=$(F_CPU))"

soc-status:
	$(SOC_POWER) status

# Manual power rounds (no relay): run before pulling J4/J5 AND before refitting
# them -- reset low, clock off, every SoC-facing Pico pin high-Z.
soc-quiesce: push-utils
	$(PICO) exec "import sys; sys.modules.pop('utils', None); from utils import soc_quiesce; soc_quiesce()"

# Hard-reset the Pico so its main.py runs (board/main.py: safe auto-boot, no boot with the
# rail off).  machine.reset can upset the host USB controller: a USB re-plug does the same.
pico-main:
	$(PICO) reset

# Install board/main.py on the Pico (runs at every Pico power-up / hard reset).
BOARD_MAIN ?= $(PICO_MK_DIR)board/main.py
push-main: push-utils
	$(PICO) cp $(BOARD_MAIN) :main.py

# Flash software reset only (no reads; SoC off): clears volatile flash state without a power cycle.
flash-reset: push-utils
	$(PICO) exec "import sys; sys.modules.pop('utils', None); from utils import flash_soft_reset; flash_soft_reset()"

# Program FLASH_FILE into the SoC boot flash via the RP2040.  program_flash reads
# the JEDEC ID first and aborts before erasing if the bus is contended (i.e. you
# forgot to pull the SoC power jumpers).  The image is streamed over `mpremote
# mount` rather than copied, so it need not fit the Pico filesystem.
flash-img: push-utils
	$(PICO) mount . exec "import sys; sys.path.append('/'); sys.modules.pop('utils', None); from utils import program_flash; program_flash('$(FLASH_FILE)')"

# Boot-flash backup / restore (SoC unpowered).  flash-backup saves exactly the
# sectors flashing FLASH_FILE would erase; flash-restore programs BACKUP back.
# Recipes as greyhound-ihp-v1 pico.mk; games default BACKUP = flash-backup.bin here (git-ignored).
BACKUP ?= flash-backup.bin
.PHONY: flash-backup flash-restore
flash-backup: push-utils
	@test ! -e $(BACKUP) || { echo "$(BACKUP) exists; pick another BACKUP=" >&2; exit 1; }
	@test -e $(FLASH_FILE) || { echo "$(FLASH_FILE) missing: its size picks the sectors to save" >&2; exit 1; }
	mkdir -p $(dir $(BACKUP))
	$(PICO) mount $(dir $(BACKUP)) exec "import sys; sys.path.append('/'); sys.modules.pop('utils', None); from utils import flash_backup; flash_backup('$(notdir $(BACKUP))', $(shell stat -c %s $(FLASH_FILE)))"

flash-restore: push-utils
	$(PICO) mount $(dir $(BACKUP)) exec "import sys; sys.path.append('/'); sys.modules.pop('utils', None); from utils import program_flash; program_flash('$(notdir $(BACKUP))')"

# Settings record (common/CONFIG.md) at CFG_ADDR: rewrites only that 4 KB sector; game images never reach it.
# SoC unpowered as for flash-img.  make set-volume VOL=0..15 (8 = original level).
# Default: the last sector of the fitted chip (program_flash base < 0 = from the JEDEC size): 0x3FF000 on 4 MB,
# 0x7FF000 on 8 MB, 0xFFF000 on 16 MB. A 4 MB-layout single game on a bigger chip: CFG_ADDR=0x3FF000.
CFG_RECORD  ?= python3 $(PICO_MK_DIR)../../../common/cfg_record.py
PICO_CFG_SECTOR := 4096
CFG_ADDR    ?= -$(PICO_CFG_SECTOR)
CFG_FILE    ?= cfg_sector.bin
.PHONY: set-volume
set-volume: push-utils
	@test -n "$(VOL)" || { echo "usage: make set-volume VOL=0..15"; exit 1; }
	$(CFG_RECORD) gen $(CFG_FILE) --sfx-vol $(VOL)
	$(PICO) mount . exec "import sys; sys.path.append('/'); sys.modules.pop('utils', None); from utils import program_flash; program_flash('$(CFG_FILE)', base=$(CFG_ADDR))"
	rm -f $(CFG_FILE)

# Push the board helpers onto the Pico (utils precompiled; rebuilt when utils.py changes).
push-utils: $(BOARD_UTILS_MPY)
	@v=$$($(PICO) exec "import sys; v = sys.implementation._mpy; print('%d.%d' % (v & 0xFF, v >> 8 & 3))" | tr -d '\r') && \
	  [ "$$v" = "$(MPY_VER)" ] || { echo "Pico runs mpy v$$v, expected v$(MPY_VER) (update MPY_VER / mpy-cross)"; exit 1; }
	$(PICO) cp $(BOARD_UTILS_MPY) $(BOARD_WINBOND) : + exec "$(PICO_DROP_PY)"

$(BOARD_UTILS_MPY): $(BOARD_UTILS)
	@command -v $(MPY_CROSS) >/dev/null || { echo "$(MPY_CROSS) not found: pip install mpy-cross"; exit 1; }
	@$(MPY_CROSS) --version | grep -q "mpy v$(MPY_VER)" || \
	  { echo "$(MPY_CROSS) does not emit mpy v$(MPY_VER): $$($(MPY_CROSS) --version)"; exit 1; }
	@mkdir -p $(PICO_BUILD)
	$(MPY_CROSS) -march=$(MPY_ARCH) -o $@ $<

# Boot firmware that loads its own bitstream (CPU -> REG_BITSTREAM): no Pico bitstream.
# Reports config_busy rises (CPU booted + loading) and whether core_sleep went high
# (wfi: Doom died in I_Error/trap; the games loop forever).
FW_WINDOW_MS ?= 5000
fw-probe: push-utils
	$(PICO) exec "import sys; sys.modules.pop('utils', None); from utils import fw_probe; fw_probe(freq=$(F_CPU), window_ms=$(FW_WINDOW_MS))"

# Boot the SoC: release the flash bus, clocked reset (10 ms), deassert reset (the games
# load their own bitstream). SoC powered first (soc-on); refuses if the strap reads off.
boot:
	$(PICO) exec "import sys; sys.modules.pop('utils', None); from utils import boot_soc; boot_soc(freq=$(F_CPU))"

# Pad mode (PAD_UART.md, sharing option A): board GPIO8 (UART1 TX -> SoC SER_RX) high-Z so the external pad
# bridge drives SER_RX. Run after boot; "resume" = no soft reset (that would stop the SoC clock).
PAD_SOC_RX_PIN := 8
pad-mode:
	$(PICO) resume exec "import machine; machine.Pin($(PAD_SOC_RX_PIN), machine.Pin.IN)"

# Stream the SoC UART to your terminal (Ctrl-C to stop).  Attaches AFTER the SoC
# is already running, so it misses any one-shot boot banner -- use `boot-console`
# to catch that.
# "resume" = no soft reset (that would stop the SoC clock).
console:
	$(PICO) resume exec "import sys; sys.modules.pop('utils', None); from utils import uart_console; uart_console($(BAUD))"

# Release the SoC while ALREADY listening, then stream -- catches the one-shot
# boot banner that `boot` + `console` misses.  Restore the SoC power first.
HOLD ?= 0
boot-console: push-utils
	$(PICO) exec "import sys; sys.modules.pop('utils', None); from utils import boot_console; boot_console(freq=$(F_CPU), baud=$(BAUD), hold_wp_hold=bool($(HOLD)))"
