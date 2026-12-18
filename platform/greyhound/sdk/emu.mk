# emu.mk — run EMU_IMAGE in the rvsim emulator (tools/rvsim): UART/console text to
# $(EMU_DIR)/console.txt, framebuffer PPMs every EMU_FRAME_MS + final.png.
# Includers set EMU_IMAGE and EMU_EXPECT: wfi (firmware ends in wfi) or limit (never sleeps).
# Modified for open-silicon-arcade: rvsim and its scripts are found next to this file (EMU_SDK).
#   make emu [EMU_MS=60000] [EMU_FRAME_MS=5000]
#   make profile  # cycles per function/subsystem from PROF_START_MS to PROF_END_MS -> $(EMU_DIR)/profile.{txt,json}
#   make dhist    # PSRAM data accesses by object (symbol / zone block) and function, same window as
#                 profile -> $(EMU_DIR)/dhist_report.txt + dhist.json (tools/rvsim/dhist.py)
#   make check-decode  # rvsim decoder vs objdump: EMU_ELF + every 16-bit encoding -> $(EMU_DIR)/check_decode.txt
#   make frames [FRAMES_REF=<other build>/emu/frames.txt]  # fb hash per marker hit keyed by FRAMES_KEY_SYM
#                 (default gametic) -> $(EMU_DIR)/frames.txt; with FRAMES_REF: frames_cmp.py check
# What-ifs (all targets): EMU_ICACHE=size,line,ways,hit,miss = fabric I-cache (rvsim -I; icache_fb RTL
# 8192,32,1,3,162) serving the flash code of EMU_ELF (-Y, as if linked into the code window);
# EMU_OPTS = more rvsim options. EMU_FABRIC_DATA=base,size = fabric data window (rvsim -V, DATA_STORE=fabric)
# served by the fabric D-cache EMU_FABRIC_DCACHE on the I-cache's Pmod engine (-J).
EMU_SDK      := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))
RVSIM        ?= $(EMU_SDK)/tools/rvsim/rvsim
HOST_CC      ?= cc
EMU_DIR      ?= emu
EMU_MS       ?= 60000
EMU_FRAME_MS ?= 5000
EMU_EXPECT   ?= wfi
EMU_ELF      ?= $(EMU_IMAGE:.bin=.elf)
EMU_CROSS    ?= $(or $(RISCV_EXE_PREFIX),$(CROSS),riscv-none-elf-)
emu_sym       = 0x$(shell $(EMU_CROSS)nm $(EMU_ELF) | awk '$$3 == "$(1)" {print $$1}')
# Optional frame marker: EMU_ELF + EMU_MARK_SYM (a function called once per frame).
EMU_MARK_ADDR = $(if $(EMU_MARK_SYM),$(call emu_sym,$(EMU_MARK_SYM)))
EMU_RC_wfi    = 0
EMU_RC_limit  = 1

PROF_START_MS ?= 300000
PROF_END_MS   ?= 900000
PROFILE_PY    ?= $(EMU_SDK)/tools/rvsim/profile.py

DHIST_PY        ?= $(EMU_SDK)/tools/rvsim/dhist.py
CHECK_DECODE_PY ?= $(EMU_SDK)/tools/rvsim/check_decode.py
FRAMES_CMP_PY   ?= $(EMU_SDK)/tools/rvsim/frames_cmp.py
FRAMES_KEY_SYM  ?= gametic
FRAMES_MS       ?= 600000
FRAMES_TXT       = $(EMU_DIR)/frames.txt
FRAMES_REF      ?=

EMU_ICACHE    ?=
EMU_OPTS      ?=
TEXT_RANGE_PY ?= $(EMU_SDK)/tools/rvsim/text_range.py
EMU_FABRIC_DATA   ?=
# Flash chip bytes (rvsim -b; empty = rvsim default 4 MB). Follows the build's FLASH_SIZE knob.
EMU_FLASH_SIZE    ?= $(FLASH_SIZE)
EMU_FABRIC_DCACHE ?= 8192,32,2,4,wt,2,158,158,25
RVSIM_OPTS     = $(if $(EMU_FLASH_SIZE),-b $(EMU_FLASH_SIZE)) $(if $(EMU_ICACHE),-I $(EMU_ICACHE) -Y $(shell python3 $(TEXT_RANGE_PY) $(EMU_ELF) \
                   --nm $(EMU_CROSS)nm)) $(if $(EMU_FABRIC_DATA),-V $(EMU_FABRIC_DATA) -J -d $(EMU_FABRIC_DCACHE)) \
                 $(EMU_OPTS)

.PHONY: emu profile dhist check-decode frames
emu: $(EMU_IMAGE) $(RVSIM)
	rm -rf $(EMU_DIR) && mkdir -p $(EMU_DIR)
	$(RVSIM) $(RVSIM_OPTS) -t $(EMU_MS) -F $(EMU_DIR) -p $(EMU_FRAME_MS) $(if $(EMU_MARK_ADDR),-m $(EMU_MARK_ADDR)) \
	  $(EMU_IMAGE) > $(EMU_DIR)/console.txt; \
	  rc=$$?; ffmpeg -loglevel error -y -i $(EMU_DIR)/final.ppm $(EMU_DIR)/final.png; \
	  test $$rc -eq $(EMU_RC_$(EMU_EXPECT)) || { echo "emu: exit $$rc, expected $(EMU_EXPECT)" >&2; exit 1; }

$(RVSIM): $(RVSIM).c
	$(HOST_CC) -O2 -Wall -Wextra -o $@ $<

profile: $(EMU_IMAGE) $(RVSIM)
	mkdir -p $(EMU_DIR)
	$(RVSIM) $(RVSIM_OPTS) -q -t $(PROF_END_MS) -S $(PROF_START_MS) -P $(EMU_DIR)/prof_raw.txt $(EMU_IMAGE); \
	  test $$? -le $(EMU_RC_limit)
	python3 $(PROFILE_PY) $(EMU_DIR)/prof_raw.txt $(EMU_ELF) --nm $(EMU_CROSS)nm --top 20 \
	  --json $(EMU_DIR)/profile.json | tee $(EMU_DIR)/profile.txt

check-decode: $(EMU_IMAGE) $(RVSIM)
	mkdir -p $(EMU_DIR)
	python3 $(CHECK_DECODE_PY) $(EMU_ELF) $(EMU_IMAGE) --rvsim $(RVSIM) --cross $(EMU_CROSS) \
	  $(if $(EMU_FLASH_SIZE),--flash-size $(EMU_FLASH_SIZE)) > $(EMU_DIR)/check_decode.txt; \
	  rc=$$?; python3 $(CHECK_DECODE_PY) --exhaustive --rvsim $(RVSIM) --cross $(EMU_CROSS) >> $(EMU_DIR)/check_decode.txt; \
	  rc2=$$?; cat $(EMU_DIR)/check_decode.txt; test $$rc -eq 0 -a $$rc2 -eq 0

frames: $(EMU_IMAGE) $(RVSIM)
	mkdir -p $(EMU_DIR)
	$(RVSIM) $(RVSIM_OPTS) -q -t $(FRAMES_MS) -m $(EMU_MARK_ADDR) -K $(call emu_sym,$(FRAMES_KEY_SYM)) -H $(FRAMES_TXT) \
	  $(EMU_IMAGE) 2> $(EMU_DIR)/frames_log.txt; rc=$$?; cat $(EMU_DIR)/frames_log.txt; test $$rc -le $(EMU_RC_limit)
	$(if $(FRAMES_REF),python3 $(FRAMES_CMP_PY) $(FRAMES_REF) $(FRAMES_TXT))

dhist: $(EMU_IMAGE) $(RVSIM)
	mkdir -p $(EMU_DIR)
	$(RVSIM) $(RVSIM_OPTS) -q -t $(PROF_END_MS) -S $(PROF_START_MS) -D $(EMU_DIR)/dhist.txt $(EMU_IMAGE); \
	  test $$? -le $(EMU_RC_limit)
	python3 $(DHIST_PY) $(EMU_DIR)/dhist.txt $(EMU_ELF) --nm $(EMU_CROSS)nm --json $(EMU_DIR)/dhist.json \
	  | tee $(EMU_DIR)/dhist_report.txt
