# Makefile — Wolfenstein 3D (Wolf4SDL, shareware 1.4 data) on greyhound_v1, feasibility port.
#
# Platform layer: ../start.S (shared with Doom), greyhound.ld adapted from ../doom, libc_backend.c (newlib syscalls) own, video on the designer's
# vga_framebuffer_periph (160x120), no sound, no input (attract demo loop).
#   make            # wolf3d-full.bin = code + data pack at DATA_FLASH_OFFSET
#   make emu        # rvsim (../emu.mk): EMU_MS, frames in emu/, frame marker = frame_mark (SDL_Flip)
#   make profile    # cycles per function, PROF_START_MS..PROF_END_MS
# Game data: the shareware v1.4 *.WL1 files in WL1_DIR (not in git; see README.md).
# DEMOTEST=1 skips the title/credits/high-score pages (upstream option): straight into the demos.

CROSS   ?= riscv-none-elf-
CC       = $(CROSS)gcc
CXX      = $(CROSS)g++
OBJCOPY  = $(CROSS)objcopy
SIZE     = $(CROSS)size

GAMES    := ../../..
SDK      := ../sdk
BSP      := $(SDK)/bsp
BSP_UART := $(BSP)/drivers/EF_UART
COMMON   := $(GAMES)/common
# Engine fork (submodule); upstream files the port replaces stay in the fork but are not built.
WOLF     := $(GAMES)/engines/wolf4sdl
WOLF_UNUSED := id_pm.cpp id_sd.cpp sdl_winmain.cpp
# Shareware v1.4 data files (*.WL1, gitignored).
WL1_DIR  ?= data
# Pinned fabric design headers: $(BITSTREAMS)/<pkg>/icache_fb/<top>.h, package picked per design.
BITSTREAMS := $(GAMES)/bitstreams/greyhound
# __FILE__ strings as built in greyhound-ihp-v1 firmware/wolf3d (byte-identical images).
FILE_MAP := -fmacro-prefix-map=$(WOLF)/=wolf4sdl/ -fmacro-prefix-map=$(COMMON)/=../common/ \
            -fmacro-prefix-map=$(BSP)/=../bsp/

include $(SDK)/config.mk
# Half-rate fb444h designs run the CPU at this clock (image F_CPU and the Pico boot clock).
HALF_RATE_F_CPU := 50350000
# Pico boot clock per BOARD_WIRING for the pico.mk clock goals (`make boot BOARD_WIRING=v4h-d1`); builds keep F_CPU.
# 50.35 MHz has no RP2040 PLL setting (clk_sys 4 x 50.35 = 201.4 MHz: machine.freq ValueError); 50.4 MHz does
# (201.6 = 12 x 84 / 5). The image keeps F_CPU 50.35 MHz: +0.1 % on audio pitch, tics and UART baud, harmless.
HALF_RATE_BOOT_HZ := 50400000
BOARD_F_CPU_v4h-d1 := $(HALF_RATE_BOOT_HZ)
BOARD_F_CPU_v4h-t5 := $(HALF_RATE_BOOT_HZ)
PICO_CLOCK_GOALS := soc-on boot fw-probe console
ifneq ($(and $(BOARD_F_CPU_$(BOARD_WIRING)),$(filter $(PICO_CLOCK_GOALS),$(MAKECMDGOALS))),)
ifneq ($(origin F_CPU),command line)
F_CPU := $(BOARD_F_CPU_$(BOARD_WIRING))
endif
endif

MARCH    ?= rv32imac_zicsr_zcb_zcmp_zba_zbb_zbs
ABI      ?= ilp32
OPT      ?= -O2
PSRAM_MODE ?= QPI
DEMOTEST ?= 0
# FB_VIEW=1: 3D view rendered at fb size straight into the fb (fb_view.h); 0 = 320x200 in PSRAM.
FB_VIEW ?= 1
# FBV_MODE (fb_view.h): 2 = strips composed in SRAM (default), 1 = PSRAM back buffer, 0 = direct (flickers).
FBV_MODE ?= 2
# RAY_STEP=2: rays for the even columns only (the 160-wide fb shows only those; wl_draw.cpp). 1 = all 320.
# FB_VIEW renders at fb width, so one ray per column there.
RAY_STEP ?= $(if $(filter 1,$(FB_VIEW)),1,2)
# Hot code + data in SRAM: section list (sram_text.ld) copied to gen/sram_text.ld; /dev/null = none.
SRAM_TEXT_LD ?= $(if $(filter 1,$(SOUND)),sram_text_snd$(if $(FABRIC),_fab).ld,sram_text.ld)
# FRAME_MARK=1: per-frame write to FABRIC_BASE+0x400004 (rvsim -M timing; not for the designer fb on silicon).
FRAME_MARK ?= 0
EXTRA_CFLAGS ?=
# SOUND=1: digitized sound effects (sd_i2s.cpp) on icache_fb SND_DESIGN (fb + audio_i2s) instead of the designer
# fb: pin plan v3 (user 2026-11-19) = Pmod I2S2 in J3 (Bank0), FRAME_MARK J13.1 (Bank3), buttons J13.2/J13.3:
# p8di3 (default; = p8di + button inputs, gate passed 2026-11-19) or p8di. p8di2 (pin plan v2, I2S2 in J13) is
# refused: timing-marginal at 25 MHz (I2S next to J13 crowds fb_vga), hangs on silicon.
# Its header icache_fb/<FB_TOP>.h (bringup design build, not in git) is looked up in FB_HDR_DIR. SOUND=0: silent (sd_null.cpp), fb design from EXTRA_CFLAGS (default vga_framebuffer_periph).
# Pin plan v4 (user 2026-11-22, only the VGA board differs; I2S2 J13 = Bank3, FRAME_MARK J6.4 = Bank2):
# p8di4f (TinyVGA J5, icache_fb map), fb444_d1 (D1: PmodVGA J3 + J5, palette, no I$), p4dp (PmodVGA + PSRAM,
# palette, 4 KB I$; replaces p8dp, which did not close timing), p8dpn (PmodVGA + PSRAM, p8di4f map, no palette).
# 50.35 MHz (F_CPU=50350000, the store-only half-rate fb444 core, no I$, no fabric loads): fb444h_d1 (PmodVGA,
# palette), fb444h_t5 (TinyVGA J5, RGB222 dither).
SOUND ?= 0
SND_DESIGN ?= p8di3
SND_DESIGNS := p8di p8di3 p8di4f fb444_d1 p4dp p8dpn fb444h_d1 fb444h_t5
ifeq ($(filter $(SND_DESIGNS),$(SND_DESIGN)),)
$(error SND_DESIGN=$(SND_DESIGN): one of $(SND_DESIGNS))
endif
# Header top: icache_fb/<top>.h in FB_HDR_DIR.
FB_TOP_fb444_d1 := fb444_d1
FB_TOP_fb444h_d1 := fb444h_d1
FB_TOP_fb444h_t5 := fb444h_t5
# Half-rate designs: fabric core on every 2nd CPU clock, stores only (FB_STORE_ONLY), F_CPU fixed.
HALF_RATE_DESIGNS := fb444h_d1 fb444h_t5
HALF_RATE_CLK_DIV := 2
HALF_RATE := $(filter $(HALF_RATE_DESIGNS),$(SND_DESIGN))
$(if $(and $(HALF_RATE),$(filter-out $(HALF_RATE_F_CPU),$(F_CPU))),$(error SND_DESIGN=$(SND_DESIGN) runs at F_CPU=$(HALF_RATE_F_CPU)))
FABRIC_CLK_DIV := $(if $(HALF_RATE),$(HALF_RATE_CLK_DIV),1)
HALF_FLAGS := $(if $(HALF_RATE),-DFABRIC_CLK_DIV=$(FABRIC_CLK_DIV) -DFB_STORE_ONLY=1)
FB_TOP := $(or $(FB_TOP_$(SND_DESIGN)),icache_fb_$(SND_DESIGN))
FB_PKG_icache_fb_p8di3  := p8di3-2d396287
FB_PKG_icache_fb_p8di4f := p8di4f-5eea6dc2
FB_PKG_icache_fb_p4dp   := p4dp-43be1852
FB_PKG_icache_fb_p8dpn  := p8dpn-7381f79b
FB_PKG_fb444_d1         := fb444d1-7ba4927c
FB_PKG_fb444h_d1        := fb444h-6b7c885
FB_PKG_fb444h_t5        := fb444h-6b7c885
FB_HDR_DIR ?= $(BITSTREAMS)/$(FB_PKG_$(FB_TOP))
$(if $(and $(filter 1,$(SOUND)),$(if $(FB_PKG_$(FB_TOP)),,x)),$(if $(filter command line,$(origin FB_HDR_DIR)),,$(error $(FB_TOP): no pinned header package (set FB_HDR_DIR))))
# FB_PALETTE (common/fb.c): none (fb byte = RGB332) | pal_en (fb444_d1, p4dp: PAL_EN in ctrl word 2; none =
# monitor A/B) | tag (entries in the I$ tag tail; no current design). With a palette the fb byte is the Wolf3D colour index, SDL_SetPalette
# uploads 0x0RGB and fades cost no redraw. PMODVGA_SWAP=1: PmodVGA headers the other way round (pal_en only).
FB_PALETTE_fb444_d1 := pal_en
FB_PALETTE_p4dp     := pal_en
FB_PALETTE_fb444h_d1 := pal_en
FB_PALETTE ?= $(if $(filter 1,$(SOUND)),$(or $(FB_PALETTE_$(SND_DESIGN)),none),none)
PMODVGA_SWAP ?= 0
FB_PAL_FLAGS_none   :=
FB_PAL_FLAGS_pal_en := -DFB_PAL_EN=1 -DPMODVGA_SWAP=$(PMODVGA_SWAP)
FB_PAL_FLAGS_tag    := -DFB_PAL_TAG=1
$(if $(filter-out none pal_en tag,$(FB_PALETTE)),$(error FB_PALETTE=$(FB_PALETTE): none, pal_en or tag))
# PSRAM_FREAD=1: SoC PSRAM QPI reads with 0Bh + 4 wait cycles instead of EBh + 6 (common/psram.c, as Doom).
PSRAM_FREAD ?= 0
FREAD_FLAGS := $(if $(filter 1,$(PSRAM_FREAD)),-DPSRAM_QPI_FAST_READ=1)
# FB_CFG_RETRY=1: bitstream load with resync, hash check and retry (common/fab_cfg.c; as Doom's D1 images).
FB_CFG_RETRY ?= 0
FB_CFG_FLAGS := $(if $(filter 1,$(FB_CFG_RETRY)),-DFB_CFG_RETRY=1)
FB_CFG_C     := $(if $(filter 1,$(FB_CFG_RETRY)),$(COMMON)/fab_cfg.c)
# CODE_STORE=fabric (icache_fb designs with a code window: p8di4f, p4dp, p8dpn, p8di3, p8di): functions listed in
# FABRIC_TEXT_LD (tools/fabric_pick.py: profile pick, boot path excluded) run from the window. wolf3d-full.bin
# carries them at FABRIC_LOAD_OFFSET; fabric_data_init (start.S, FABRIC_CODE_COPY) copies them through the
# window into the Pmod PSRAM code store at boot. FAB_CODE_BITS 18 (p8di4f / p4dp / p8dpn): 256 KB window.
CODE_STORE ?= flash
FABRIC := $(filter fabric,$(CODE_STORE))
$(if $(and $(FABRIC),$(filter-out 1,$(SOUND))),$(error CODE_STORE=fabric needs SOUND=1 (icache_fb design)))
$(if $(and $(FABRIC),$(filter fb444_d1 $(HALF_RATE_DESIGNS),$(SND_DESIGN))),$(error CODE_STORE=fabric: $(SND_DESIGN) has no I$$))
FABRIC_TEXT_LD ?= $(if $(FABRIC),fabric_text_snd.ld,/dev/null)
FABRIC_LOAD_OFFSET := 0x300000
FAB_CODE_SIZE := 0x40000
comma := ,
FABRIC_FLAGS := $(if $(FABRIC),-DFABRIC_CODE_COPY)
FABRIC_LDFLAGS = $(if $(FABRIC),-Wl$(comma)--defsym$(comma)_sifabric_text=$(FABRIC_LOAD_ADDR))
AUD_TICK_CLKS := 2048
# rvsim: the icache_fb ready bit needs the I$ model (p8di / p8di2 = p8dn closure: Doom FABRIC_ICACHE_p8dn); no code in its window.
# CODE_STORE=fabric: the window = the Pmod PSRAM at power-up (field 6 psram: 0xFF), filled only by the boot copy.
# I$ bytes per design (p4dp: one data SRAM, the other holds the palette).
SND_ICACHE_BYTES_p4dp := 4096
SND_ICACHE_BYTES := $(or $(SND_ICACHE_BYTES_$(SND_DESIGN)),8192)
SND_EMU_ICACHE = $(SND_ICACHE_BYTES),32,1,4,188,$(if $(FABRIC),psram,0)
SND_EMU_OPTS = -I $(SND_EMU_ICACHE) -f $(F_CPU) -a 1,$(FABRIC_CLK_DIV),$(AUD_TICK_CLKS)
# SND_VOL: sfx volume build default 0..15 (8 = original level), used when no valid config record
# (common/CONFIG.md, `make set-volume VOL=n`) is in flash.
SND_VOL ?= 4
# SND_BLOCK=n: block mixing (n samples per refill, Doom's i_sound_pwm.c port; asm fast-path interrupt). 0 = one per irq.
SND_BLOCK ?= 0
ifeq ($(SOUND),1)
SOUND_FLAGS := -DFB_ICACHE_FB -DFB_ICACHE_TOP=$(FB_TOP) -I$(FB_HDR_DIR) -DSND_VOL=$(SND_VOL) \
    $(if $(filter-out 0,$(SND_BLOCK)),-DSND_BLOCK=$(SND_BLOCK))
SD_SRC := sd_i2s.cpp
SD_C := $(COMMON)/cfg_store.c
EMU_OPTS += $(SND_EMU_OPTS)
else
SOUND_FLAGS :=
SD_SRC := sd_null.cpp
SD_C :=
endif
# PAD=1: SNES pad over UART RX (common/pad_uart.c, PAD_UART.md) -> key events; default 0 = binary unchanged.
PAD ?= 0
ifeq ($(PAD),1)
PAD_FLAGS := -DPAD=1
PAD_C := $(COMMON)/pad_uart.c
else
PAD_FLAGS :=
PAD_C :=
endif
# MENU_EXT=1: Wolf3D as one game of the multi-game flash whose selector (../boot_select, SEL_MENU=1) shows the menu
# and loads the bitstream (needs PAD=1 FB_CFG_RETRY=1, the selector's design): the fabric is kept (CFG S, no
# selftest), the loading screen continues the menu until the sign-on screen takes over (loading_pct.h measured in
# rvsim with LOADING_PROFILE=1), every exit restarts through the selector, whose menu waits. Records at the fixed SRAM addresses
# of ../../../common/handoff.mk. 0 = standalone (identical binary).
MENU_EXT ?= 0
LOADING_PROFILE ?= 0
include $(COMMON)/handoff.mk
ifeq ($(MENU_EXT),1)
ifeq ($(filter board,$(MAKECMDGOALS)),)
$(if $(filter 1,$(PAD)),,$(error MENU_EXT=1 needs PAD=1))
$(if $(filter 1,$(FB_CFG_RETRY)),,$(error MENU_EXT=1 needs FB_CFG_RETRY=1))
endif
include $(COMMON)/menu/menu.mk
MENU_FLAGS := -DMENU_EXT=1 -DLOADING_ANIM=1 -DFBCON_SINK=1 -DLOADING_GRID=1 -DCFG_SKIP_SAME=1 $(MENU_CFG_FLAGS) \
    $(HANDOFF_CFLAGS) $(if $(filter 1,$(LOADING_PROFILE)),-DLOADING_PROFILE=1)
MENU_LDFLAGS := $(HANDOFF_LDFLAGS)
MENU_C := $(COMMON)/menu/menu.c $(COMMON)/menu/menu_core.c $(COMMON)/menu/menu_load.c
else
MENU_FLAGS :=
MENU_LDFLAGS :=
MENU_C :=
endif
# Loading events (sign-on logo fill, the combo's menu bar) also from the init's table math
# (common/wolf3d/wolf_loading.cpp __wrap_*).
LOADING_LDFLAGS := -Wl,--wrap=tan,--wrap=atan,--wrap=sinf
# Flash: code below DATA_FLASH_OFFSET (greyhound.ld flash region), data pack above; 4 MB chip.
DATA_FLASH_OFFSET := 0x100000
FLASH_SIZE ?= 4194304
# IMAGE_BASE = flash offset the image is linked for: 0 = boots from reset; else one game of a multi-game
# flash, started by ../boot_select at IMAGE_BASE + 0x80. Data pack / fabric part offsets stay image-relative.
IMAGE_BASE ?= 0
IMAGE_ALIGN := 65536
$(if $(shell test $$(($(IMAGE_BASE) % $(IMAGE_ALIGN))) -eq 0 || echo bad),$(error IMAGE_BASE=$(IMAGE_BASE): not 64 KB-aligned))
IMAGE_LDFLAGS := $(if $(filter-out 0,$(IMAGE_BASE)),-Wl$(comma)--defsym$(comma)__image_base=$(IMAGE_BASE))
FABRIC_LOAD_ADDR := $(shell echo $$(($(IMAGE_BASE) + $(FABRIC_LOAD_OFFSET))))
# Settings record (common/CONFIG.md): last 4 KB sector of the flash (any FLASH_SIZE); images end below it.
CFG_SECTOR := 4096
CFG_FLASH_DEF := 4190208
CFG_FLASH_ADDR := $(shell echo $$(($(FLASH_SIZE) - $(CFG_SECTOR))))
IMAGE_LIMIT := $(shell echo $$(($(CFG_FLASH_ADDR) - $(IMAGE_BASE))))
IMAGE_FLAGS := $(if $(filter-out 0,$(IMAGE_BASE)),-DIMAGE_BASE=$(IMAGE_BASE)UL) \
               $(if $(filter-out $(CFG_FLASH_DEF),$(CFG_FLASH_ADDR)),-DCFG_FLASH_ADDR=$(CFG_FLASH_ADDR)u)

COMMON_FLAGS := -march=$(MARCH) -mabi=$(ABI) $(OPT) -fno-shrink-wrap-separate -fno-pic \
    -fomit-frame-pointer -flto -ffunction-sections -fdata-sections --specs=nano.specs \
    -DF_CPU=$(F_CPU)UL -DUART_BAUDRATE=$(BAUDRATE)UL -DBAUDRATE=$(BAUDRATE)UL \
    -DDATA_FLASH_OFFSET=$(DATA_FLASH_OFFSET)UL -DWOLF_PSRAM_MODE=PSRAM_MODE_$(PSRAM_MODE) \
    -DDATADIR=\"\" $(if $(filter 1,$(DEMOTEST)),-DDEMOTEST) -DFRAME_MARK=$(FRAME_MARK) -DRAY_STEP=$(RAY_STEP) -DFB_VIEW=$(FB_VIEW) -DFBV_MODE=$(FBV_MODE) \
    -I. -Isdl -I$(WOLF) -I$(COMMON) -I$(BSP) -I$(BSP_UART) $(SOUND_FLAGS) $(PAD_FLAGS) \
    $(FB_PAL_FLAGS_$(FB_PALETTE)) $(FB_CFG_FLAGS) $(FREAD_FLAGS) $(FABRIC_FLAGS) $(IMAGE_FLAGS) $(HALF_FLAGS) $(FILE_MAP) \
    $(MENU_FLAGS) $(EXTRA_CFLAGS)
CFLAGS   := $(COMMON_FLAGS) -std=gnu17 -Wall -ffreestanding
CXXFLAGS := $(COMMON_FLAGS) -std=gnu++11 -fno-exceptions -fno-rtti -fno-threadsafe-statics \
    -fno-use-cxa-atexit -Wno-write-strings -Wno-narrowing -include compat.h
LDFLAGS  := -march=$(MARCH) -mabi=$(ABI) $(OPT) -flto -ffunction-sections -fdata-sections -ffreestanding -nostartfiles --specs=nano.specs \
    -Wl,-T,greyhound.ld -Wl,-Map,gen/wolf3d.map -Wl,--defsym,__text_pad=0 \
    -Wl,--defsym,__data_store_fabric=0 -Wl,--gc-sections -Wl,--no-warn-rwx-segments -Wl,--strip-debug \
    $(FABRIC_LDFLAGS) $(IMAGE_LDFLAGS) $(MENU_LDFLAGS) $(LOADING_LDFLAGS)

WOLF_SRCS := $(filter-out $(addprefix $(WOLF)/,$(WOLF_UNUSED)),$(wildcard $(WOLF)/*.cpp))
PLAT_CXX  := sdl_shim.cpp $(SD_SRC) id_pm_flash.cpp wolf_loading.cpp
PLAT_C    := libc_backend.c $(COMMON)/libc_rofs.c $(COMMON)/fb.c $(COMMON)/fbcon.c $(COMMON)/psram.c $(BSP_UART)/EF_UART.c $(PAD_C) $(SD_C) \
             $(FB_CFG_C) $(MENU_C)
OBJS := $(patsubst %.cpp,obj/%.o,$(notdir $(WOLF_SRCS) $(PLAT_CXX))) \
        $(patsubst %.c,obj/%.o,$(notdir $(PLAT_C))) obj/start.o
# greyhound.ld (from ../doom) includes these; only the SRAM list is used here, the rest stay empty.
GEN_LD := gen/text_order.ld gen/fabric_data.ld gen/fabric_bss.ld
DATA_FILES := VSWAP AUDIOHED AUDIOT GAMEMAPS MAPHEAD VGADICT VGAGRAPH VGAHEAD

vpath %.cpp $(WOLF) . $(COMMON)/wolf3d
vpath %.c . $(COMMON) $(COMMON)/menu $(BSP_UART)

.PHONY: all clean
all: wolf3d-full.bin

obj/%.o: %.cpp $(wildcard *.h sdl/*.h $(WOLF)/*.h) gen/flags.txt | obj
	$(CXX) $(CXXFLAGS) -c -o $@ $<
obj/%.o: %.c gen/flags.txt | obj
	$(CC) $(CFLAGS) -c -o $@ $<
# common/libc_rofs.c: file opens / reads are loading events (rofs_event, libc_backend.c)
obj/libc_rofs.o: CFLAGS += -DROFS_EVENT=1
# start.S has config #ifdefs (FABRIC_CODE_COPY, IRQ_VEC_SRAM): rebuild on a flag change like the C objects.
obj/start.o: ../start.S gen/flags.txt | obj
	$(CC) $(CFLAGS) -c -o $@ $<
obj gen:
	mkdir -p $@

# Rebuild everything when the flags change.
gen/flags.txt: FORCE | gen
	@echo '$(CXXFLAGS) $(CFLAGS) $(LDFLAGS)' | cmp -s - $@ || echo '$(CXXFLAGS) $(CFLAGS) $(LDFLAGS)' > $@
.PHONY: FORCE
FORCE:

$(GEN_LD): | gen
	touch $@

gen/sram_text.ld: FORCE | gen
	@cmp -s $(SRAM_TEXT_LD) $@ || cp $(SRAM_TEXT_LD) $@

gen/fabric_text.ld: FORCE | gen
	@cmp -s $(FABRIC_TEXT_LD) $@ || cp $(FABRIC_TEXT_LD) $@

# fb.c embeds the design header: a header swapped in place (same name, new bits) must rebuild it.
FB_HEADER := $(if $(filter 1,$(SOUND)),$(FB_HDR_DIR)/icache_fb/$(FB_TOP).h)
obj/fb.o: $(FB_HEADER)

obj/sdl_shim.o obj/menu.o: $(if $(MENU_C),$(GEN_MENU))
wolf3d.elf: $(OBJS) greyhound.ld $(GEN_LD) gen/sram_text.ld gen/fabric_text.ld
	$(CXX) $(LDFLAGS) -o $@ $(OBJS)
	$(SIZE) $@

wolf3d.bin: wolf3d.elf
	$(OBJCOPY) -O binary -R .fabric_text $< $@

gen/vswap.wl1: $(WL1_DIR)/VSWAP.WL1 tools/vswap_flash.py | gen
	python3 tools/vswap_flash.py $< $@

gen/data.pak: gen/vswap.wl1 $(addprefix $(WL1_DIR)/,$(addsuffix .WL1,$(filter-out VSWAP,$(DATA_FILES)))) tools/mkpak.py
	python3 tools/mkpak.py $@ $(filter-out tools/mkpak.py,$^)

wolf3d-full.bin: wolf3d.bin gen/data.pak
	@test $$(stat -c %s wolf3d.bin) -le $$(($(DATA_FLASH_OFFSET))) || { echo "code > DATA_FLASH_OFFSET" >&2; exit 1; }
	cp wolf3d.bin $@
	truncate -s $$(($(DATA_FLASH_OFFSET))) $@
	cat gen/data.pak >> $@
ifneq ($(FABRIC),)
	@test $$(stat -c %s $@) -le $$(($(FABRIC_LOAD_OFFSET))) || { echo "data pak reaches FABRIC_LOAD_OFFSET" >&2; exit 1; }
	$(OBJCOPY) -O binary -j .fabric_text wolf3d.elf gen/fabric.bin
	@test $$(stat -c %s gen/fabric.bin) -gt 0 || { echo "CODE_STORE=fabric: empty .fabric_text" >&2; exit 1; }
	@test $$(stat -c %s gen/fabric.bin) -le $$(($(FAB_CODE_SIZE))) || { echo "fabric code > window" >&2; exit 1; }
	truncate -s $$(($(FABRIC_LOAD_OFFSET))) $@
	cat gen/fabric.bin >> $@
	@echo "fabric code: $$(stat -c %s gen/fabric.bin) bytes at $(FABRIC_LOAD_OFFSET)"
endif
	@test $$(stat -c %s $@) -le $(IMAGE_LIMIT) || { echo "image at $(IMAGE_BASE) reaches the config sector" >&2; exit 1; }
	@echo "image: $$(stat -c %s $@) bytes at $(IMAGE_BASE) (flash $(FLASH_SIZE))"

# make board: the board-default image for the wiring on the bench (firmware/ play-wolf), prints its sha.
# v3 = pin plan v3, silicon-proven (snd-v3-p8di3); v4-* = pin plan v4 images (v4b packages).
BOARD_WIRING ?= v3
BOARD_VARS_v3        := SOUND=1 FRAME_MARK=1
BOARD_VARS_v4-d1pal  := SOUND=1 PAD=1 FRAME_MARK=1 FB_CFG_RETRY=1 PSRAM_FREAD=1 SND_DESIGN=fb444_d1
BOARD_VARS_v4-p8di4f := SOUND=1 PAD=1 FRAME_MARK=1 FB_CFG_RETRY=1 PSRAM_FREAD=1 SND_DESIGN=p8di4f \
                        CODE_STORE=fabric SND_BLOCK=4
BOARD_VARS_v4h-d1    := SOUND=1 PAD=1 FRAME_MARK=1 FB_CFG_RETRY=1 PSRAM_FREAD=1 SND_DESIGN=fb444h_d1 \
                        F_CPU=$(HALF_RATE_F_CPU)
BOARD_VARS_v4h-t5    := SOUND=1 PAD=1 FRAME_MARK=1 FB_CFG_RETRY=1 PSRAM_FREAD=1 SND_DESIGN=fb444h_t5 \
                        F_CPU=$(HALF_RATE_F_CPU)
BOARD_VARS_v4-p4dp   := SOUND=1 PAD=1 FRAME_MARK=1 FB_CFG_RETRY=1 PSRAM_FREAD=1 SND_DESIGN=p4dp \
                        CODE_STORE=fabric SND_BLOCK=4
BOARD_VARS_v4-p8dpn  := SOUND=1 PAD=1 FRAME_MARK=1 FB_CFG_RETRY=1 PSRAM_FREAD=1 SND_DESIGN=p8dpn \
                        CODE_STORE=fabric SND_BLOCK=4
.PHONY: board
board:
	$(if $(BOARD_VARS_$(BOARD_WIRING)),,$(error BOARD_WIRING=$(BOARD_WIRING): use v3, v4-d1pal, v4-p8di4f, v4-p4dp, v4-p8dpn, v4h-d1 or v4h-t5))
	$(MAKE) $(BOARD_VARS_$(BOARD_WIRING)) wolf3d-full.bin
	@echo "board image ($(BOARD_WIRING)): $$(sha256sum wolf3d-full.bin)"

clean:
	rm -rf obj gen wolf3d.elf wolf3d.bin wolf3d-full.bin emu

# rvsim (../emu.mk)
EMU_IMAGE    := wolf3d-full.bin
EMU_ELF      := wolf3d.elf
EMU_EXPECT   := limit
EMU_MARK_SYM := frame_mark
EMU_CROSS    := $(CROSS)
FRAMES_KEY_SYM := frameon
include $(SDK)/emu.mk

# RP2040 (Pico) plumbing, as for Doom (../sdk/pico.mk): flash-img, soc-off / soc-on, boot, console, set-volume.
FLASH_FILE ?= wolf3d-full.bin
# set-volume writes the record this build's firmware reads (FLASH_SIZE - 4 KB), not pico.mk's chip-end default.
CFG_ADDR   ?= $(CFG_FLASH_ADDR)
include $(SDK)/pico.mk
