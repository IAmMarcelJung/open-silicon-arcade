# fb444h: store-only fb444 for a 50.35 MHz CPU clock (half-rate core), see fb444h.sv. Sim: make -C tb
#   TOP=fb444h_d1 (default): PmodVGA J3 + J5, I2S2 J13, FRAME_MARK J6.4 (pin plan v4)
#   TOP=fb444h_t5: TinyVGA J5, same otherwise.   Seed: make -B SEED=<n> (checked: d1 6, t5 27; README.md)
RTL = ../../../lib/fabric_lib.sv ../psram_qspi/qspi_mem.sv ../audio_pwm/audio_pwm_core.sv \
      ../audio_i2s/audio_i2s_core.sv ../icache_fb/icache_fb.sv fb444h.sv
TOP ?= fb444h_d1
PCF_CONSTRAINTS = $(abspath $(TOP).pcf)
PRE_PLACE ?= $(abspath fb444h_place.py)
SEED ?=

include ../../../makefile.include
NEXTPNR_FLAGS += $(if $(SEED),--seed $(SEED))
