# icache_fb: fb + instruction cache (see icache_fb.sv). TOP = variant:
#   icache_fb_f8 (default) flash, 8 KB cache, 160x120 fb, tags in the fb tail; icache_fb_f4 4 KB +
#   tag SRAM; icache_fb_f8lb 8 KB + letterbox fb; icache_fb_p4 / _p8 code in PSRAM; icache_fb_p8ds
#   = p8d + audio pwm (pins: icache_fb.pcf + icache_fb_audio.pcf); icache_fb_p8di = p8d + audio i2s
#   (Pmod I2S2 in J3: icache_fb.pcf + icache_fb_i2s.pcf); pin plan v2: icache_fb_p8dn2 / _p8di2 (FRAME_MARK
#   J3.3, buttons J3.1/2, I2S2 in J13); pin plan v3: icache_fb_p8dn3 / _p8di3 (FRAME_MARK J13.1, buttons
#   J13.2/3, I2S2 in J3).  Sim: make -C tb
#   RGB444 (PmodVGA in J3 + J5): fb444_d1 = fb444.sv (fb + palette + i2s, no cache; I2S2 J13, FRAME_MARK
#   J6.4, pcf fb444_d1.pcf).
RTL = ../../../lib/fabric_lib.sv ../psram_qspi/qspi_mem.sv ../audio_pwm/audio_pwm_core.sv \
      ../audio_i2s/audio_i2s_core.sv icache_fb.sv $(if $(FB444_TOP),fb444.sv)
TOP ?= icache_fb_f8
FB444_TOP = $(findstring fb444,$(TOP))
# Common pin plan tops *p8di4* (TinyVGA J3) / *p8di4f* (TinyVGA J5): icache_fb_v4.pcf + TinyVGA pcf + i2s in J13.
# *p8dp* / *p4dp*: PmodVGA (RGB444 design 2) on the same plan (icache_fb_pvga.pcf).
PVGA_TOP  = $(or $(findstring p8dp,$(TOP)),$(findstring p4dp,$(TOP)))
V4_TOP    = $(or $(findstring p8di4,$(TOP)),$(PVGA_TOP))
VGA_PCF   = $(if $(PVGA_TOP),icache_fb_pvga.pcf,$(if $(V4_TOP),$(if $(findstring p8di4f,$(TOP)),icache_fb_tvga_j5.pcf,icache_fb_tvga_j3.pcf)))
# Pin plan v2 tops (also seed wrappers) *p8dn2* / *p8di2*: base icache_fb_v2.pcf (FRAME_MARK J3.3, buttons
# J3.1/2), i2s in J13. Plan v1 audio tops *p8ds* / *p8di*: base icache_fb.pcf + audio pins (J13 lower row / J3).
# Pin plan v3 tops *p8dn3* / *p8di3*: base icache_fb_v3.pcf (FRAME_MARK J13.1, buttons J13.2/3), i2s in J3.
V2_TOP    = $(or $(findstring p8dn2,$(TOP)),$(findstring p8di2,$(TOP)))
V3_TOP    = $(or $(findstring p8dn3,$(TOP)),$(findstring p8di3,$(TOP)))
# *p8dpm* / *p8di4fm*: FRAME_MARK on J3.9 instead of J6.4 (icache_fb_v4m.pcf)
V4M_TOP   = $(or $(findstring p8dpm,$(TOP)),$(findstring p8di4fm,$(TOP)))
BASE_PCF  = $(if $(V4M_TOP),icache_fb_v4m.pcf,$(if $(V4_TOP),icache_fb_v4.pcf,$(if $(V2_TOP),icache_fb_v2.pcf,$(if $(V3_TOP),icache_fb_v3.pcf,icache_fb.pcf))))
AUDIO_PCF = $(if $(findstring p8di2,$(TOP))$(V4_TOP),icache_fb_i2s_j13.pcf,$(if $(findstring p8di,$(TOP)),icache_fb_i2s.pcf,$(if $(findstring p8ds,$(TOP)),icache_fb_audio.pcf)))
PCF_CONSTRAINTS = $(abspath $(if $(FB444_TOP),fb444_d1.pcf,$(if $(AUDIO_PCF)$(V2_TOP)$(V3_TOP),$(TOP).pcf,icache_fb.pcf)))
# pre-place: i2s core next to its pads (icache_fb_place.py)
export ICF_I2S_PADS = $(if $(findstring p8di2,$(TOP))$(FB444_TOP)$(V4_TOP),j13,j3)
PRE_PLACE ?= $(abspath icache_fb_place.py)

include ../../../makefile.include

ifneq ($(AUDIO_PCF)$(V2_TOP)$(V3_TOP),)
$(TOP).fasm: $(TOP).pcf
$(TOP).pcf: $(BASE_PCF) $(AUDIO_PCF) $(VGA_PCF)
	cat $^ > $@
endif
