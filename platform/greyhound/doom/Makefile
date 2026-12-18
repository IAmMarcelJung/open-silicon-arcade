# Makefile — greyhound_v1 Doom port
#
# Toolchain: riscv32-unknown-elf (matches greyhound hello_world firmware)
# Arch:      MARCH ?= rv32imac_zicsr_zcb_zcmp_zba_zbb_zbs (CV32E40X; MARCH=rv32ima_zicsr = no C/Zb, see MARCH below)
#
# Build output:
#   doom.elf       — ELF with full debug info
#   doom.bin       — raw binary, programmed at flash offset 0x00000000
#   doom-full.bin  — doom.bin + stripped WAD appended at WAD_FLASH_OFFSET (384 KB)
#
# Video = the designer's vga_framebuffer_periph: its bitstream is embedded and
# loaded by the CPU (REG_BITSTREAM); no Pico bitstream.  stdout = on-screen
# console (../../../common/fbcon.c; the UART TX pad does not work on the die we tested).
# See README.md for the full bring-up flow.  Quick start (SoC unpowered to flash):
#   make            # build doom-full.bin (auto-generates the stripped WAD)
#   make flash      # program code + WAD (~3.6 MB) via the RP2040
#   make flash-code # program only doom.bin; the WAD at WAD_FLASH_OFFSET stays
#   make fw-probe   # SoC powered: boot; core_sleep high = I_Error/trap (Doom died)
#   make board-default  # the board default image (BOARD_DEFAULT below; header icache_fb_p8di3.h via EXTRA_CFLAGS)

CROSS    ?= riscv-none-elf-
CC        = $(CROSS)gcc
OBJCOPY   = $(CROSS)objcopy
SIZE      = $(CROSS)size

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
GAMES     := ../../..
DOOM_SRC  := $(GAMES)/engines/doom_riscv/src
SDK       := ../sdk
BSP       := $(SDK)/bsp
BSP_UART  := $(BSP)/drivers/EF_UART
COMMON    := $(GAMES)/common
# Pinned fabric design headers ($(GAMES)/bitstreams/greyhound/<pkg>/<dir>/<top>.h), picked by design; EXTRA_CFLAGS=-I<dir>
# still overrides them (searched first).
BITSTREAMS := $(GAMES)/bitstreams/greyhound
FB_PKG_vga_framebuffer_periph := vga_framebuffer_periph-bab5ed3c
FB_PKG_icache_fb_p8di3  := p8di3-2d396287
FB_PKG_icache_fb_p8di4f := p8di4f-5eea6dc2
FB_PKG_icache_fb_p4dp   := p4dp-43be1852
FB_PKG_icache_fb_p8dpn  := p8dpn-7381f79b
FB_PKG_fb444_d1         := fb444d1-7ba4927c
FB_PKG_fb444h_d1        := fb444h-6b7c885
FB_PKG_fb444h_t5        := fb444h-6b7c885

# WAD file to embed.  doom1-min.wad is doom1.wad with sound/music/MIDI lumps
# stripped (no-sound port) so firmware + WAD fit the board's 4 MB flash.
# Regenerate with: python3 tools/strip_wad.py doom1.wad doom1-min.wad
# FREEDOOM=1|2: the free (BSD) Freedoom IWAD instead (phase 1 = Doom episodes, phase 2 = Doom II maps; fetch with
# $(GAMES)/tools/fetch_freedoom.sh), cut to FD_MAPS by $(GAMES)/tools/wad_subset.py: only the textures, flats and
# sprites those maps need, sfx (SND_SFX) at FD_SFX_RATE. FD_MAPS must hold a map of one of the IWAD's demos (DEMO1:
# E1M6 / MAP03). Default = the DEMO1 map alone (fits the 4 MB layouts); a whole episode needs a 16 MB flash:
#   make doom-full.bin <image vars> FREEDOOM=1 [FD_MAPS=E1M1-E1M9] [FD_MODE=retail for maps beyond episode 1]
FREEDOOM  ?=
FD_MAPS_1 := E1M6
FD_MAPS_2 := MAP03
FD_MODE_1 := shareware
FD_MODE_2 := commercial
FD_MAPS   ?= $(FD_MAPS_$(FREEDOOM))
FD_MODE   ?= $(FD_MODE_$(FREEDOOM))
FD_SFX_RATE := 11025
FD_TAG     = $(subst $(comma),_,$(FD_MAPS))
$(if $(FREEDOOM),$(if $(FD_MODE),,$(error FREEDOOM=$(FREEDOOM): 1 or 2)))
# Game mode of the generated d_main (tools/shareware_d_main.py); DOOM_WARP=E1M6|MAP07 starts that map at once in
# god mode (rvsim per-map speed runs).
IWAD_MODE ?= $(or $(FD_MODE),shareware)
DOOM_WARP ?=
ifneq ($(FREEDOOM),)
WAD_SRC   ?= freedoom$(FREEDOOM).wad
WAD_FILE  ?= gen/freedoom$(FREEDOOM)-$(FD_TAG)$(if $(filter 1,$(SOUND)),-snd).wad
endif
WAD_FILE  ?= $(if $(filter 1,$(SOUND)),doom1-snd$(if $(filter big,$(SND_LAYOUT)),-big).wad,doom1-min.wad)
WAD_SRC   ?= doom1.wad

# Doom runs at the 25 MHz VGA pixel clock with the designer's vga_framebuffer_periph.
# 50 MHz needs a fabric design that holds timing there (vga_fb50h passes 45, see perf/PERF.md):
# make F_CPU=50000000 FB_DESIGN_FLAGS=-DFB_VGA_FB50H
F_CPU ?= 25175000
FB_DESIGN_FLAGS ?=
# Display back-end, one per bitstream (VGA Pmod J5 and LCD Pmod J3 can both stay plugged in):
#   vga (default, FB_DESIGN_FLAGS picks the VGA design) | lcd (lcd_fb, any F_CPU the fabric holds)
#   | lcd-lean (lcd_lean, 25 MHz class). Not DISPLAY: that is the X11 variable.
VIDEO_OUT ?= vga
FB_FLAGS_lcd      := -DFB_LCD_FB
FB_FLAGS_lcd-lean := -DFB_LCD_LEAN
ifneq ($(VIDEO_OUT),vga)
ifeq ($(FB_FLAGS_$(VIDEO_OUT)),)
$(error VIDEO_OUT=$(VIDEO_OUT): use vga, lcd or lcd-lean)
endif
FB_DESIGN_FLAGS := $(FB_FLAGS_$(VIDEO_OUT))
endif
# 160x120 4:3 fullscreen (Doom rows y * 200 / 120); VIDEO_FLAGS= for the 160x100 letterbox.
VIDEO_FLAGS ?= -DVIDEO_FULLSCREEN
# Reduced-pixel rendering (engine/, i_video.c): low detail (160 columns, only the shown one written)
# + only the shown rows drawn. RENDER_DETAIL=high = stock 320-column drawers; RENDER_ROWS=all = every row.
RENDER_DETAIL ?= low
RENDER_ROWS   ?= shown
# FB_RENDER=1: render straight into the fabric framebuffer (engine/fb_screen.h); screens[0] (PSRAM) is only used
# while needed (wipe, automap, menu open). FB_READS=1: exact spectre fuzz that reads the fb (needs fb reads
# working at the clock); 0 = read-free dark pattern.
FB_RENDER     ?= 0
FB_READS      ?= 0
# PALETTE_MAP=old|lut: fb colour mapping (old = per-channel rounding; lut = perceptual-nearest 32 KB table, looked worse on the monitor).
PALETTE_MAP   ?= old
# DITHER=1: 2x2 ordered dither of the 3D view (4 palette maps by pixel parity, FB_RENDER only; +1 KB SRAM, ~3% time).
DITHER        ?= 0
# FB_CFG_RETRY=1 (default): fabric bitstream load with resync, hash check and retry (../../../common/fab_cfg.c) + a boot
# diag line held FB_CFG_HOLD_MS on screen (boot debug images: 15000). 0 = plain fb_load.
FB_CFG_RETRY  ?= 1
FB_CFG_HOLD_MS ?= 0
FB_CFG_FLAGS  := $(if $(filter 1,$(FB_CFG_RETRY)),-DFB_CFG_RETRY=1 -DFB_CFG_HOLD_MS=$(FB_CFG_HOLD_MS))
# FB_RENDER builds have their own code layout files (SRAM pick, window list, flash order): *_fb.ld.
FB_SUF        := $(if $(filter 1,$(FB_RENDER)),_fb)
# WAD_XIP=<mask>: lumps read in place from the WAD in flash, not copied to PSRAM (engine/w_xip.h:
# 1 flats, 2 wall patches, 4 sprites).
WAD_XIP       ?= 0
# WAD_FAB=<mask>: same lump ranges (+ 8 COLORMAP, 16 composite textures) copied on first use into the fabric code window above the
# code (Pmod PSRAM, read through the fabric I$); needs CODE_STORE=fabric CODE_LOAD=copy.
WAD_FAB       ?= 0
# PSRAM_FREAD=1 (default since the fr8-cr board default): SoC PSRAM QPI reads with 0Bh + 4 wait cycles instead of
# EBh + 6 (-4 clk per read); 0 = EBh.
PSRAM_FREAD   ?= 1
# PAD=1: SNES pad over UART RX (common/PAD_UART.md, i_pad.c), polled per tic; 0 = no input, identical binary.
PAD           ?= 0
# PAD_LOG=1 (with PAD=1): pad events, state changes and poll-gap stats on UART TX (rvsim: make pad-emu).
PAD_LOG       ?= 0
PAD_FLAGS     := $(if $(filter 1,$(PAD)),-DPAD=1 $(if $(filter 1,$(PAD_LOG)),-DPAD_LOG=1))
# QUIT_RESTART=1: menu Quit Game restarts from the flash reset vector (the image at flash 0 boots again: Doom, or the
# boot selector of a multi-game flash); 0 = vanilla, the CPU sleeps on the last frame (i_system.c I_Quit).
QUIT_RESTART  ?= 1
QUIT_FLAGS    := $(if $(filter 0,$(QUIT_RESTART)),-DQUIT_RESTART=0)
# MENU=1: boot menu before Doom (../../../common/menu/menu.c, README "Boot menu"): logo, title, game list, pad (D-pad, A/Start)
# or countdown; Quit Game returns to it. 0 = straight into Doom (identical binary). gen/menu_cfg.h from:
MENU           ?= 0
MENU_TITLE     ?= GREYHOUND - IHP SG13G2
MENU_LOGO      ?=
MENU_LOGO_W    ?= 152
# Colours: common/menu/menu_colours.h (all platforms); MENU_BG / MENU_FG / MENU_HI = RRGGBB only to try others.
MENU_TIMEOUT_S ?= 5
MENU_TAGLINE_FONT ?= sans10
# LOADING_ANIM=1 (with MENU=1): after the pick the menu stays up with "STARTING DOOM", a bar driven by the boot console
# events (loading_pct.h, measured in rvsim) and, LOADING_GRID=1, the logo's chip grid filling; the console text goes
# to UART only, I_Error / traps show on screen. LOADING_PROFILE=1: FRAME_MARK strobe per event (tools/loading_table.py).
LOADING_ANIM   ?= 1
LOADING_GRID   ?= 1
LOADING_PROFILE ?= 0
# CFG_SKIP_SAME=1 (with MENU=1, FB_CFG_RETRY=1): Quit restarts without reloading the same bitstream (one-shot SRAM
# handoff, ../../../common/fab_cfg.h), so the video keeps running from the game through the menu; 0 = always load.
# CFG_SKIP_TEST=badhash: test build whose Quit hands over a wrong hash (the next boot must load).
CFG_SKIP_SAME  ?= 1
CFG_SKIP_TEST  ?=
# CFG_SKIP_SELFTEST=1 (with CFG_SKIP_SAME): a boot that kept the fabric skips fb_selftest (it clobbers the picture)
# and the black clear, so the screen goes from the previous image straight to the menu / loading screen.
CFG_SKIP_SELFTEST ?= 1
# MENU_EXT=1: Doom as one game of the multi-game flash whose selector (../boot_select, SEL_MENU=1) shows the menu
# and loads the bitstream: no menu_run here; the loading screen continues the selector's menu (redrawn only when the
# fabric was reloaded), Quit returns to the selector's menu, which waits. Implies MENU=1; the warm-restart records
# sit at the fixed SRAM addresses of ../../../common/handoff.mk. 0 = standalone (identical binary).
MENU_EXT       ?= 0
include $(COMMON)/handoff.mk
MENU_EXT_ON    := $(filter 1,$(MENU_EXT))
MENU_ON        := $(or $(filter 1,$(MENU)),$(MENU_EXT_ON))
LOADING_ON     := $(and $(MENU_ON),$(filter 1,$(LOADING_ANIM)))
MENU_FLAGS     := $(if $(MENU_ON),-DMENU=1 -Igen -I$(COMMON)/menu) \
                  $(if $(LOADING_ON),-DLOADING_ANIM=1 -DFBCON_SINK=1 $(if $(filter 1,$(LOADING_GRID)),-DLOADING_GRID=1) \
                    $(if $(filter 1,$(LOADING_PROFILE)),-DLOADING_PROFILE=1)) \
                  $(if $(and $(MENU_ON),$(filter 1,$(CFG_SKIP_SAME)),$(filter 1,$(FB_CFG_RETRY))),-DCFG_SKIP_SAME=1 \
                    $(if $(filter badhash,$(CFG_SKIP_TEST)),-DCFG_SKIP_TEST_BADHASH=1) \
                    $(if $(filter 1,$(CFG_SKIP_SELFTEST)),-DCFG_SKIP_SELFTEST=1)) \
                  $(if $(MENU_EXT_ON),-DMENU_EXT=1 $(HANDOFF_CFLAGS))
MENU_LDFLAGS   := $(if $(MENU_EXT_ON),$(HANDOFF_LDFLAGS))
GEN_MENU       := gen/menu_cfg.h
MENU_CFG_PY    := $(COMMON)/menu/menu_cfg.py
MENU_CFG_ARGS   = $(if $(MENU_LOGO),--logo $(MENU_LOGO) --width $(MENU_LOGO_W)) $(if $(MENU_BG),--bg $(MENU_BG)) $(if $(MENU_FG),--fg $(MENU_FG)) $(if $(MENU_HI),--hi $(MENU_HI)) \
                  --timeout $(MENU_TIMEOUT_S) --title "$(MENU_TITLE)" --tagline-font $(MENU_TAGLINE_FONT)
# FRAME_LOG=N: one UART line "FT gametic frames cycles" every N frames (i_video.c, tools/frame_log.py); 0 = off.
FRAME_LOG     ?= 0
# FRAME_MARK=1: strobe register write per frame (Pmod J13 pin 1, needs a bitstream with it) for `make la-fps`.
FRAME_MARK    ?= 0
# FRAME_MARK=2: + strobes at the frame phases (3 = and inside the tic): d_main.c / d_net.c are regenerated with PHASE_CALL around each phase call.
PHASE_MAIN    := TryRunTics=1 G_Ticker=1 D_Display=1 R_RenderPlayerView=1 ST_Drawer=1 HU_Drawer=1 AM_Drawer=1 M_Drawer=2
PHASE_NET     := G_Ticker=1
# FRAME_MARK=3: + level 2 inside the tic (4: + a strobe pair per thinker call, ~1700 strobes per frame) (g_game.c, p_tick.c regenerated too; M_Ticker/G_BuildTiccmd per tic).
PHASE_MAIN_3  := M_Ticker=1 G_BuildTiccmd=1
PHASE_NET_3   := M_Ticker=2 G_BuildTiccmd=1
PHASE_GAME_3  := G_ReadDemoTiccmd=2 P_Ticker=1 ST_Ticker=1 AM_Ticker=1 HU_Ticker=1
PHASE_TICK_3  := P_PlayerThink=1 P_RunThinkers=1 P_UpdateSpecials=1 P_RespawnSpecials=1
PHASE_TICK_4  := Thinker:currentthinker->function.acp1=1
PHASE_ON      := $(filter 2 3 4,$(FRAME_MARK))
RENDER_FLAGS  := $(if $(filter high,$(RENDER_DETAIL)),-DRENDER_HIGH_DETAIL) \
                 $(if $(filter all,$(RENDER_ROWS)),-DRENDER_ALL_ROWS) -DWAD_XIP=$(WAD_XIP) -DWAD_FAB=$(WAD_FAB) -DFRAME_LOG=$(FRAME_LOG) -DFRAME_MARK=$(FRAME_MARK) -DFB_RENDER=$(FB_RENDER) -DFB_READS=$(FB_READS) -DPALETTE_MAP_LUT=$(if $(filter lut,$(PALETTE_MAP)),1,0) -DDITHER=$(DITHER) \
                 -DPSRAM_QPI_FAST_READ=$(PSRAM_FREAD)
# SoC clock + UART baud from the shared config.mk (single source of truth).
include $(SDK)/config.mk

# ---------------------------------------------------------------------------
# Flags
# ---------------------------------------------------------------------------
# ISA: CV32E40X C/Zcb/Zcmp/Zba/Zbb/Zbs (Zcmt left out: weak GCC/ld support); MARCH=rv32ima_zicsr = no C/Zb.
# LIB_MARCH links libgcc/newlib from another multilib: without C in MARCH the driver picks rv32ia (no M in
# libgcc), so default to rv32im there; C MARCHes get rv32imac ("."). LIB_MARCH= keeps the driver's pick.
MARCH      ?= rv32imac_zicsr_zcb_zcmp_zba_zbb_zbs
ABI        ?= ilp32
MARCH_BASE := $(firstword $(subst _, ,$(MARCH)))
LIB_MARCH  ?= $(if $(findstring c,$(MARCH_BASE)),,rv32im_zicsr)
LIB_DIRS   := $(if $(LIB_MARCH),$(foreach l,libgcc.a libc_nano.a,\
                -L$(dir $(shell $(CC) -march=$(LIB_MARCH) -mabi=$(ABI) -print-file-name=$(l)))))
ARCH_FLAGS := -march=$(MARCH) -mabi=$(ABI) $(LIB_DIRS)
# GCC 15 -O2: separate shrink-wrapping suppresses Zcmp cm.push/pop; =no (default with Zcmp) keeps them.
SHRINK_WRAP_SEPARATE ?= $(if $(findstring zcmp,$(MARCH)),no,yes)
SHRINK_WRAP_FLAGS    := $(if $(filter no,$(SHRINK_WRAP_SEPARATE)),-fno-shrink-wrap-separate)
# Variant knobs (optimisation experiments): make OPT=-Os PSRAM_MODE=SPI
OPT          ?= -O2
EXTRA_CFLAGS ?=
# PSRAM bus mode after boot: SPI | QSPI | QPI (start.S resets the chip to SPI first).
PSRAM_MODE   ?= QPI

# Hot code + data in internal SRAM: one .text.<name> / .sbss.<name> ... per function / static (names
# survive LTO); greyhound.ld includes gen/sram_text.ld (copy of SRAM_TEXT_LD) in .sram_text.
# SRAM_TEXT_LD=/dev/null: code in flash, data in PSRAM.
# IRQ_VEC=sram: vector table in SRAM (start.S) so fabric IRQ handlers in .sram_text are reachable; flash = default.
IRQ_VEC       ?= flash
SECTION_FLAGS := -ffunction-sections -fdata-sections $(if $(filter sram,$(IRQ_VEC)),-DIRQ_VEC_SRAM)
# newlib malloc reserve beside the zone (i_system.c, default 64 KB): W_Init needs ~40 B per WAD lump (shareware 1.2 k
# lumps; Freedoom subsets up to 2.4 k).
MALLOC_RESERVE_KB ?= $(if $(FREEDOOM),$(FD_MALLOC_RESERVE_KB))
FD_MALLOC_RESERVE_KB := 160
SECTION_FLAGS += $(if $(MALLOC_RESERVE_KB),-DMALLOC_RESERVE_KB=$(MALLOC_RESERVE_KB)u)
# SOUND=1: sound effects on the fabric audio block next to icache_fb (i_sound_pwm.c replaces
# riscv/s_sound.c; its handler sits in SRAM: needs IRQ_VEC=sram). AUDIO_NXT = samples per write (core
# NXT). AUDIO_OUT = pwm (audio_pwm, 2400 fabric clocks per sample = 10.49 kHz) or i2s (audio_i2s,
# Pmod I2S2 in J3, 2048 = 12.29 kHz). rvsim: EMU_OPTS="-a $(AUDIO_NXT),1,<clocks per sample>".
SOUND         ?= 0
AUDIO_NXT     ?= 1
AUDIO_OUT     ?= pwm
AUD_TICK_CLKS_pwm := 2400
AUD_TICK_CLKS_i2s := 2048
ifeq ($(SOUND),1)
ifneq ($(IRQ_VEC),sram)
$(error SOUND=1 needs IRQ_VEC=sram)
endif
ifeq ($(AUD_TICK_CLKS_$(AUDIO_OUT)),)
$(error AUDIO_OUT=$(AUDIO_OUT): pwm or i2s)
endif
SECTION_FLAGS += -DAUD_NXT=$(AUDIO_NXT) -DAUD_TICK_CLKS=$(AUD_TICK_CLKS_$(AUDIO_OUT))u
# FABRIC_CLK_DIV = CPU clocks per fabric core clock (2 = half-rate fabric, e.g. fb444h at 50.35 MHz): audio rate.
FABRIC_CLK_DIV ?= 1
SECTION_FLAGS += $(if $(filter-out 1,$(FABRIC_CLK_DIV)),-DFABRIC_CLK_DIV=$(FABRIC_CLK_DIV))
# FB_STORE_ONLY=1: the fabric design answers no loads (fb.c: no read-back, no I$ invalidate / ready poll).
FB_STORE_ONLY ?= 0
SECTION_FLAGS += $(if $(filter 1,$(FB_STORE_ONLY)),-DFB_STORE_ONLY=1)
# SND_BLOCK = samples mixed per refill (asm fast path; AUDIO_NXT=1 only; 0 = one per interrupt). 4 keeps the
# refill inside 2 sample periods with 8 channels (8: 0.002 s/frame faster, ~4 missed refills/s).
SND_BLOCK     ?= $(if $(filter 1,$(AUDIO_NXT)),4,0)
SECTION_FLAGS += -DSND_BLOCK=$(SND_BLOCK)
# SND_VOL = sfx volume at boot (0..15, linear, 8 = stock level; Options menu scale) unless the settings record
# (../../../common/CONFIG.md, make set-volume) holds one.
SND_VOL       ?= 4
SECTION_FLAGS += -DSND_VOL=$(SND_VOL) -DCFG_STORE=1
endif
# SOUND=1 flash layouts (doom1-snd.wad = doom1-min + the SND_SFX lumps; WAD length from its header):
#   SND_LAYOUT=c   (4 MB): boot 0..0x30000, WAD at 0x30000, fabric part at 0x3D0000 (192 KB), 43 gameplay sfx
#   SND_LAYOUT=big (>= 8 MB, FLASH_SIZE): boot + WAD as without sound (0x60000), fabric part at FLASH_SIZE - 256 KB
#     (0x7C0000 for 8 MB), all 55 sfx
#   SND_LAYOUT=flash (4 MB, code in the boot flash, no fabric part): boot 0..0x50000, WAD at 0x50000, 43 sfx
#     (D1_PRESET: lean fabric without I$; own SRAM pick sram_text_snd_fb.ld + text_order_snd_fb.ld, FB_RENDER=1 only)
# Other builds: WAD at 0x60000, fabric part at 0x3C0000, 4 MB.
SND_LAYOUT ?= c
SND_SFX_C := PISTOL SHOTGN SGCOCK ITEMUP WPNUP GETPOW OOF NOWAY PUNCH PLPAIN PLDETH DOROPN DORCLS BDOPN BDCLS \
  SWTCHN SWTCHX PSTART PSTOP STNMOV TELEPT BAREXP POSIT1 POSIT2 POSIT3 POSACT POPAIN PODTH1 PODTH2 PODTH3 \
  BGSIT1 BGSIT2 BGACT BGDTH1 BGDTH2 CLAW FIRSHT FIRXPL SGTSIT SGTATK SGTDTH DMACT DMPAIN
SND_SFX_BIG := $(SND_SFX_C) SAWUP SAWIDL SAWFUL SAWHIT RLAUNC RXPLOD SLOP BRSSIT BRSDTH PDIEHI TINK ITMBK
SND_BIG := $(filter big,$(SND_LAYOUT))
SND_FLASH := $(filter flash,$(SND_LAYOUT))
SND_SFX ?= $(if $(SND_BIG),$(SND_SFX_BIG),$(SND_SFX_C))
SND_WAD_OFFSET    := $(if $(SND_BIG),393216,$(if $(SND_FLASH),327680,196608))
# big: fabric part in the last SND_BIG_TAIL of the flash (FLASH_SIZE 8 MB = 0x7C0000; 16 MB = room for a big WAD).
SND_BIG_TAIL      := 262144
SND_FABRIC_OFFSET  = $(if $(SND_BIG),$(shell echo $$(($(FLASH_SIZE) - $(IMAGE_BASE) - $(SND_BIG_TAIL)))),3997696)
SND_FLASH_SIZE    := $(if $(SND_BIG),8388608,4194304)
comma := ,
empty :=
space := $(empty) $(empty)
SND_KEEP = $(subst $(space),$(comma),$(strip $(addprefix DS,$(SND_SFX))))
ifeq ($(SOUND),1)
SECTION_FLAGS += -DWAD_FLASH_OFFSET=$(SND_WAD_OFFSET)UL -DWAD_LEN_FROM_HDR
endif
FLASH_SIZE    ?= $(if $(filter 1,$(SOUND)),$(SND_FLASH_SIZE),4194304)
# IMAGE_BASE = flash offset the image is linked for: 0 = boots from reset; else one game of a multi-game flash,
# started by ../boot_select at IMAGE_BASE + 0x80. WAD / fabric part offsets stay image-relative.
IMAGE_BASE    ?= 0
IMAGE_ALIGN   := 65536
$(if $(shell test $$(($(IMAGE_BASE) % $(IMAGE_ALIGN))) -eq 0 || echo bad),$(error IMAGE_BASE=$(IMAGE_BASE): not 64 KB-aligned))
IMAGE_LDFLAGS := $(if $(filter-out 0,$(IMAGE_BASE)),-Xlinker --defsym=__image_base=$(IMAGE_BASE))
# Settings record (../../../common/CONFIG.md): last 4 KB sector of the flash (any FLASH_SIZE); images end below it.
CFG_SECTOR     := 4096
CFG_FLASH_DEF  := 4190208
CFG_FLASH_ADDR := $(shell echo $$(($(FLASH_SIZE) - $(CFG_SECTOR))))
SECTION_FLAGS += $(if $(filter-out 0,$(IMAGE_BASE)),-DIMAGE_BASE=$(IMAGE_BASE)UL) \
                 $(if $(filter-out $(CFG_FLASH_DEF),$(CFG_FLASH_ADDR)),-DCFG_FLASH_ADDR=$(CFG_FLASH_ADDR)u)
SND_SUF       := $(if $(filter 1,$(SOUND)),_snd)
SRAM_TEXT_LD  ?= $(if $(FABRIC),sram_text_fabric$(if $(DATA_FABRIC),_data,$(SND_SUF))$(FB_SUF)$(if $(filter 1,$(DITHER)),_dither).ld,sram_text$(SND_SUF)$(FB_SUF).ld)
GEN_SRAM_LD   := gen/sram_text.ld
MAP           := gen/doom.map
# Code store: flash = all code in the boot flash (default); fabric = sections listed in FABRIC_TEXT_LD
# (tools/fabric_text.py) run from the icache_fb code window, image doom-fabric.bin(+.hex) for the Pmod flash.
CODE_STORE    ?= flash
FABRIC        := $(filter fabric,$(CODE_STORE))
FABRIC_TEXT_LD ?= $(if $(FABRIC),fabric_text$(FB_SUF).ld,/dev/null)
GEN_FABRIC_LD := gen/fabric_text.ld
# Data store: psram = statics + heap in the SoC PSRAM (default); fabric = statics listed in FABRIC_DATA_LD /
# FABRIC_BSS_LD (tools/fabric_text.py gen-data) + the heap in the fabric D$ data window (needs CODE_STORE=fabric).
DATA_STORE    ?= psram
DATA_FABRIC   := $(filter fabric,$(DATA_STORE))
$(if $(and $(DATA_FABRIC),$(if $(FABRIC),,no)),$(error DATA_STORE=fabric needs CODE_STORE=fabric))
FABRIC_DATA_LD ?= $(if $(DATA_FABRIC),fabric_data.ld,/dev/null)
FABRIC_BSS_LD  ?= $(if $(DATA_FABRIC),fabric_bss.ld,/dev/null)
GEN_FDATA_LD  := gen/fabric_data.ld
GEN_FBSS_LD   := gen/fabric_bss.ld
# Code load (CODE_STORE=fabric): pmod = doom-fabric.bin programmed into the Pmod flash (icache_fb f8);
# copy = doom-full.bin carries it at FABRIC_LOAD_OFFSET and fabric_data_init (start.S) copies it through the
# code window into the Pmod PSRAM code store at boot (icache_fb p8d; p4dc = + D$, DATA_STORE=fabric).
CODE_LOAD     ?= $(if $(DATA_FABRIC),copy,pmod)
CODE_COPY     := $(if $(FABRIC),$(filter copy,$(CODE_LOAD)))
$(if $(and $(DATA_FABRIC),$(if $(CODE_COPY),,no)),$(error DATA_STORE=fabric needs CODE_LOAD=copy (p4dc code store = Pmod PSRAM)))
$(if $(and $(filter-out 0,$(WAD_FAB)),$(if $(CODE_COPY),,no)),$(error WAD_FAB needs CODE_STORE=fabric CODE_LOAD=copy (writable Pmod PSRAM code store)))
FABRIC_DESIGN ?= $(if $(DATA_FABRIC),p4dc,$(if $(CODE_COPY),p8d,f8))
FABRIC_LOAD_OFFSET := $(if $(filter 1,$(SOUND)),$(SND_FABRIC_OFFSET),3932160)
$(if $(and $(FABRIC),$(filter 1,$(SOUND)),$(SND_FLASH)),$(error SND_LAYOUT=flash has no fabric part: use c or big with CODE_STORE=fabric))
SECTION_FLAGS += $(if $(CODE_COPY),-DFABRIC_CODE_COPY)
# FABRIC_VERIFY=1: boot diagnostic (fabric_verify.c): window read-back vs flash + store address-bit probe.
SECTION_FLAGS += $(if $(and $(CODE_COPY),$(FABRIC_VERIFY)),-DFABRIC_VERIFY)
FABRIC_LDFLAGS := $(if $(CODE_COPY),-Xlinker --defsym=_sifabric_text=$(shell echo $$(($(IMAGE_BASE) + $(FABRIC_LOAD_OFFSET)))))
# FAB_CODE_BITS = icache_fb code window, 2^bits B. The trimmed p8di4/p8dp/p8dpn/p4dp lines use 18 = 256 KB and have no
# tCEM split: never run their PSRAM below ~21 MHz. Sizes the WAD_FAB window, fabric_verify probes, a link check.
FAB_CODE_BITS_p8di4  := 18
FAB_CODE_BITS_p8di4f := 18
FAB_CODE_BITS_p8dp   := 18
FAB_CODE_BITS_p4dp   := 18
FAB_CODE_BITS_p8dpn  := 18
FAB_CODE_BITS_DEF    := 20
FAB_CODE_BITS ?= $(or $(FAB_CODE_BITS_$(FABRIC_DESIGN)),$(FAB_CODE_BITS_DEF))
FAB_CODE_SIZE  = $(shell echo $$((1 << $(FAB_CODE_BITS))))
SECTION_FLAGS  += $(if $(and $(FABRIC),$(filter-out $(FAB_CODE_BITS_DEF),$(FAB_CODE_BITS))),-DFAB_CODE_BITS=$(FAB_CODE_BITS))
FABRIC_LDFLAGS += $(if $(and $(FABRIC),$(filter-out $(FAB_CODE_BITS_DEF),$(FAB_CODE_BITS))),-Xlinker --defsym=__fab_code_size=$(FAB_CODE_SIZE))
# FB_PALETTE = hardware palette of the RGB444 designs (fb byte = Doom colour index, PLAYPAL as 0x0RGB): none
# (RGB332 fb) | pal_en (D1 fb444_d1: ctrl word 2 PAL_EN; PMODVGA_SWAP=1 if the Pmod sits the other way round)
# | tag (D2 p8dp: entries in the I$ tag tail, tag invalidate by halfwords). D2(c) p4dp = pal_en map, fixed Pmod.
FB_PALETTE_p8dp := tag
FB_PALETTE_p4dp := pal_en
FB_PALETTE    ?= $(or $(FB_PALETTE_$(FABRIC_DESIGN)),none)
PMODVGA_SWAP  ?= 0
FB_PAL_FLAGS_none   :=
FB_PAL_FLAGS_pal_en := -DFB_PAL_EN=1 -DPMODVGA_SWAP=$(PMODVGA_SWAP)
FB_PAL_FLAGS_tag    := -DFB_PAL_TAG=1
$(if $(filter-out none pal_en tag,$(FB_PALETTE)),$(error FB_PALETTE=$(FB_PALETTE): none, pal_en or tag))
SECTION_FLAGS  += $(FB_PAL_FLAGS_$(FB_PALETTE))
# Fabric builds run on icache_fb (header icache_fb/icache_fb_<FABRIC_DESIGN>.h from the bringup design build).
ifneq ($(FABRIC),)
ifeq ($(strip $(FB_DESIGN_FLAGS)),)
FB_DESIGN_FLAGS := -DFB_ICACHE_FB -DFB_ICACHE_TOP=icache_fb_$(FABRIC_DESIGN)
else ifeq ($(filter -DFB_ICACHE_FB,$(FB_DESIGN_FLAGS)),)
$(error CODE_STORE=fabric needs the icache_fb design, not FB_DESIGN_FLAGS=$(FB_DESIGN_FLAGS))
endif
endif
# Hot flash functions at chosen XIP cache residues: TEXT_ORDER_LD (generated) -> gen/text_order.ld.
TEXT_ORDER_LD ?= $(if $(FABRIC),/dev/null,text_order$(SND_SUF)$(FB_SUF).ld)
GEN_ORDER_LD  := gen/text_order.ld
# Shift all flash code by TEXT_PAD bytes: XIP cache aliasing (layout noise) experiments. gen/layout.txt = build stamp.
TEXT_PAD      ?= 0
GEN_LAYOUT    := gen/layout.txt

# -std=gnu17: doom source uses 'false' as an enum name; GCC 15 defaults to C23 where it's a keyword
# -Wno-incompatible-pointer-types: doom info.c initialises void(*)(void*) slots with void(*)(void) functions
# Header package of the selected design (-DFB_ICACHE_TOP=<top>, else the default video design).
FB_TOP     := $(or $(patsubst -DFB_ICACHE_TOP=%,%,$(filter -DFB_ICACHE_TOP=%,$(FB_DESIGN_FLAGS))),vga_framebuffer_periph)
FB_PKG_INC := $(addprefix -I$(BITSTREAMS)/,$(FB_PKG_$(FB_TOP)) $(FB_PKG_vga_framebuffer_periph))
CFLAGS := \
    $(ARCH_FLAGS)             \
    -std=gnu17                \
    -Wall                     \
    -Wno-incompatible-pointer-types \
    $(OPT)                    \
    $(SHRINK_WRAP_FLAGS)      \
    -ffreestanding            \
    -fno-pic                  \
    -fomit-frame-pointer      \
    -nostartfiles             \
    -flto                     \
    $(SECTION_FLAGS)          \
    --specs=nano.specs        \
    -DNORMALUNIX              \
    -DF_CPU=$(F_CPU)UL        \
    -DDOOM_PSRAM_MODE=PSRAM_MODE_$(PSRAM_MODE) \
    $(FB_DESIGN_FLAGS)        \
    $(FB_CFG_FLAGS)           \
    $(PAD_FLAGS)              \
    $(QUIT_FLAGS)             \
    $(MENU_FLAGS)             \
    $(VIDEO_FLAGS)            \
    $(RENDER_FLAGS)           \
    -DUART_BAUDRATE=$(BAUDRATE)UL \
    -DBAUDRATE=$(BAUDRATE)UL  \
    -I.                       \
    -I$(DOOM_SRC)             \
    -I$(COMMON)               \
    -I$(BSP)                  \
    -I$(BSP_UART)             \
    $(EXTRA_CFLAGS)           \
    $(FB_PKG_INC)

LDFLAGS := \
    $(ARCH_FLAGS)             \
    -ffreestanding            \
    -nostartfiles             \
    -flto                     \
    -Wl,-T,greyhound.ld       \
    -Wl,-Map,$(MAP)           \
    -Wl,--defsym,__text_pad=$(TEXT_PAD) \
    -Wl,--defsym,__data_store_fabric=$(if $(DATA_FABRIC),1,0) \
    $(FABRIC_LDFLAGS)         \
    $(IMAGE_LDFLAGS)          \
    $(MENU_LDFLAGS)           \
    -Wl,--gc-sections         \
    -Wl,--no-warn-rwx-segments \
    -Wl,--strip-debug

# ---------------------------------------------------------------------------
# Engine sources (from doom_riscv, excluding platform files we replace)
# ---------------------------------------------------------------------------
include $(DOOM_SRC)/sources.mk

# Filter out files replaced by doom_riscv/src/riscv/ or our own platform code
SOURCES_doom := $(filter-out d_main.c,$(SOURCES_doom))
SOURCES_doom := $(filter-out s_sound.c,$(SOURCES_doom))
SOURCES_doom := $(filter-out $(if $(filter 2 3 4,$(FRAME_MARK)),d_net.c) $(if $(filter 3 4,$(FRAME_MARK)),g_game.c p_tick.c),$(SOURCES_doom))

# FB_RENDER: v_video.c / f_wipe.c are compiled as renamed copies; engine/fb_screen.c wraps them.
SOURCES_doom := $(filter-out $(if $(filter 1,$(FB_RENDER)),v_video.c f_wipe.c),$(SOURCES_doom))

# Port files of the engine fork + fb_screen.c (FB_RENDER target, here): built after the stock files, as in greyhound-ihp-v1.
ENGINE_OVERLAY := fb_screen.c $(addprefix $(DOOM_SRC)/,r_data.c r_draw.c r_plane.c w_wad.c)
# r_data.c joins them only with WAD_FAB composites (bit 16); otherwise it is built at its stock position.
WAD_FAB_COMP   := $(shell echo $$(( $(WAD_FAB) & 16 )))
ENGINE_OVERLAY := $(filter-out $(if $(filter 0,$(WAD_FAB_COMP)),$(DOOM_SRC)/r_data.c),$(ENGINE_OVERLAY))
SOURCES_doom := $(filter-out $(notdir $(ENGINE_OVERLAY)),$(SOURCES_doom))

# COLD_SPLIT=1: rare callees that LTO inlines into hot functions (one caller) stay out of line, so the hot code
# fits the SRAM pick (tools/src_noinline.py copies in gen/; on with FB_RENDER, whose layout files assume it).
COLD_SPLIT ?= $(FB_RENDER)
# Per-tic tickers too (run once a tic: G_Ticker's hot part is the thinker loop, now its own small function).
COLD_p_mobj   := P_XYMovement P_ZMovement P_NightmareRespawn P_RespawnSpecials
COLD_g_game   := G_DoLoadLevel G_DoReborn G_DoNewGame G_DoLoadGame G_DoSaveGame G_DoPlayDemo G_DoCompleted G_DoWorldDone
COLD_p_inter  := P_TouchSpecialThing
COLD_p_spec   := P_CrossSpecialLine P_UpdateSpecials
COLD_p_tick   := P_RunThinkers
COLD_st_stuff := ST_Ticker
COLD_hu_stuff := HU_Ticker
COLD_am_map   := AM_Ticker
COLD_wi_stuff := WI_Ticker
COLD_f_finale := F_Ticker
COLD_SRCS  := p_mobj g_game p_inter p_spec p_tick st_stuff hu_stuff am_map wi_stuff f_finale
COLD_FILES := $(if $(filter 1,$(COLD_SPLIT)),$(filter $(addsuffix .c,$(COLD_SRCS)),$(SOURCES_doom)))
SOURCES_doom := $(filter-out $(COLD_FILES),$(SOURCES_doom))
GEN_COLD := $(addprefix gen/cold_,$(COLD_FILES))

# SAVELOAD=0 (default): Load / Save Game and the quick save / load keys show a message box and never reach the file
# code (no writable files; G_DoSaveGame's buffer runs past the screens): the engine's NO_SAVELOAD switch, text
# NO_SAVELOAD_MSG in doom_platform.h; m_menu.c links in the place the former generated copy had. 1 = stock.
SAVELOAD   ?= 0
GEN_M_MENU := $(if $(filter 0,$(SAVELOAD)),$(DOOM_SRC)/m_menu.c)
SOURCES_doom := $(filter-out $(if $(GEN_M_MENU),m_menu.c),$(SOURCES_doom))
CFLAGS     += $(if $(GEN_M_MENU),-DNO_SAVELOAD)

SRCS_ENGINE := $(addprefix $(DOOM_SRC)/,$(SOURCES_doom)) $(ENGINE_OVERLAY) $(GEN_COLD) $(GEN_M_MENU)

# ---------------------------------------------------------------------------
# Platform sources (our greyhound_v1 implementations)
# ---------------------------------------------------------------------------
SRCS_PLAT := \
    ../start.S          \
    i_main.c            \
    i_system.c          \
    i_video.c           \
    $(COMMON)/doom/i_sound_stub.c \
    libc_backend.c      \
    $(COMMON)/libc_rofs.c \
    fabric_verify.c     \
    $(COMMON)/fb.c      \
    $(if $(FB_CFG_FLAGS),$(COMMON)/fab_cfg.c) \
    $(COMMON)/fbcon.c   \
    $(COMMON)/psram.c   \
    $(if $(PAD_FLAGS),i_pad.c $(COMMON)/doom/pad_doom.c $(COMMON)/pad_uart.c,$(if $(MENU_ON),$(COMMON)/pad_uart.c)) \
    $(if $(MENU_ON),$(COMMON)/menu/menu.c $(COMMON)/menu/menu_core.c $(COMMON)/menu/menu_load.c) \
    $(if $(filter 1,$(SOUND)),$(COMMON)/cfg_store.c) \
    $(BSP_UART)/EF_UART.c

# doom_riscv platform sources we inherit unchanged
# riscv/d_main.c hard-wires retail doomu.wad: build a shareware copy (generated).
GEN_D_MAIN := gen/d_main_$(IWAD_MODE)$(if $(DOOM_WARP),-$(DOOM_WARP)).c
GEN_PHASE_MAIN := gen/d_main_phase.c
GEN_PHASE_NET  := gen/d_net_phase.c
GEN_PHASE_GAME := gen/g_game_phase.c
GEN_PHASE_TICK := gen/p_tick_phase.c
GEN_V_VIDEO := gen/v_video_ram.c
GEN_F_WIPE  := gen/f_wipe_ram.c
SRCS_RISCV := \
    $(if $(filter 1,$(FB_RENDER)),$(GEN_V_VIDEO) $(GEN_F_WIPE)) \
    $(if $(filter 2 3 4,$(FRAME_MARK)),$(GEN_PHASE_MAIN) $(GEN_PHASE_NET) $(if $(filter 3 4,$(FRAME_MARK)),$(GEN_PHASE_GAME) $(GEN_PHASE_TICK)),$(GEN_D_MAIN)) \
    $(DOOM_SRC)/riscv/i_net.c   \
    $(if $(filter 1,$(SOUND)),i_sound_pwm.c,$(DOOM_SRC)/riscv/s_sound.c)

# ---------------------------------------------------------------------------
# All sources
# ---------------------------------------------------------------------------
# SPI LCD back-ends: their driver.
SRCS_PLAT += $(if $(findstring -DFB_LCD_,$(FB_DESIGN_FLAGS)),$(COMMON)/lcd.c)
SRCS := $(SRCS_ENGINE) $(SRCS_PLAT) $(SRCS_RISCV)

# ---------------------------------------------------------------------------
# Targets
# ---------------------------------------------------------------------------
# flash-img / flash-diag / flash-pins / uart-probe / console / push-utils / boot
# come from ../pico.mk (included below).
.PHONY: all clean flash flash-code FORCE board-default
# Board default image (pin plan v3, sound, 25 MHz; perf/PERF.md): fr8 + boot config retry.
BOARD_DEFAULT := CODE_STORE=fabric CODE_LOAD=copy FABRIC_DESIGN=p8di3 FRAME_MARK=1 SOUND=1 AUDIO_NXT=1 AUDIO_OUT=i2s \
                 IRQ_VEC=sram SND_LAYOUT=c FB_RENDER=1 FB_READS=0 WAD_FAB=8
board-default:
	$(MAKE) $(BOARD_DEFAULT) doom-full.bin
FORCE:

all: doom-full.bin $(if $(FABRIC),doom-fabric.hex fabric-check)

# RGB444 design 1 (lean fabric: fb + palette + audio_i2s + FRAME_MARK on the icache_fb register map, no I$): code in
# the boot flash (XIP + SRAM pick), SND_LAYOUT=flash. D1_TOP = top of the design header (icache_fb/<D1_TOP>.h via
# EXTRA_CFLAGS=-I<dir>; D1_TOP=icache_fb_p8di3 stands in for rvsim). D1_PAL = FB_PALETTE: pal_en (PLAYPAL) or none
# (fb byte shown as RGB332, the monitor A/B). rvsim: D1_EMU_OPTS (-I only for the fb/ctrl/audio decode,
# the fb at the I$ hit cost; nothing runs from the code window).
#   make d1-image [D1_TOP=<top>] [D1_PAL=none] EXTRA_CFLAGS=-I<hdr dir>
#   make d1-emu [EMU_MS=...] EXTRA_CFLAGS=-I<hdr dir>   # rvsim of the D1 image
#   make d1-layout EXTRA_CFLAGS=-I<hdr dir>            # after code/flag changes: SRAM pick + flash text order
D1_TOP      ?= fb444_d1
D1_PAL      ?= pal_en
D1_PRESET    = SOUND=1 AUDIO_NXT=1 AUDIO_OUT=i2s IRQ_VEC=sram SND_LAYOUT=flash FRAME_MARK=1 FB_RENDER=1 FB_READS=0 \
               PSRAM_FREAD=1 FB_CFG_RETRY=1 FB_CFG_HOLD_MS=0 FB_PALETTE=$(D1_PAL) \
               "FB_DESIGN_FLAGS=-DFB_ICACHE_FB -DFB_ICACHE_TOP=$(D1_TOP)"
D1_EMU_OPTS  = -I $(FABRIC_ICACHE_p8di3),0 -f $(F_CPU) -a 1,$(FABRIC_CLK_DIV),$(AUD_TICK_CLKS_i2s)
.PHONY: d1-image d1-layout d1-emu
d1-image:
	$(MAKE) $(D1_PRESET) doom-full.bin
d1-layout:
	$(MAKE) code-layout $(D1_PRESET) "EMU_OPTS=$(D1_EMU_OPTS)"
d1-emu:
	$(MAKE) emu $(D1_PRESET) "EMU_OPTS=$(D1_EMU_OPTS)"

# fb444h (L): store-only half-rate fb444 for F_CPU 50.35 MHz = the D1 recipe + FABRIC_CLK_DIV 2 + FB_STORE_ONLY
# (no fabric loads: half-rate loads failed on silicon). fb444h_d1 = PmodVGA + palette, fb444h_t5 = TinyVGA J5 (RGB332).
# rvsim: a store costs 4 CPU clocks as on icache_fb (GNT every 2nd clock, one fb write per 4).
#   make fb444h-image|fb444h-emu [FB444H_TOP=fb444h_t5] EXTRA_CFLAGS=-I<hdr dir>
FB444H_TOP   ?= fb444h_d1
FB444H_PAL_fb444h_d1 := pal_en
FB444H_PAL_fb444h_t5 := none
FB444H_F_CPU := 50350000
FB444H_PRESET = D1_TOP=$(FB444H_TOP) D1_PAL=$(FB444H_PAL_$(FB444H_TOP)) F_CPU=$(FB444H_F_CPU) FABRIC_CLK_DIV=2 FB_STORE_ONLY=1
.PHONY: fb444h-image fb444h-emu
fb444h-image:
	$(MAKE) d1-image $(FB444H_PRESET)
fb444h-emu:
	$(MAKE) d1-emu $(FB444H_PRESET)

# Design header icache_fb/<FB_ICACHE_TOP>.h as gcc finds it (first -I dir): a same-name header swap relinks.
FB_TOP_HDR := $(patsubst -DFB_ICACHE_TOP=%,icache_fb/%.h,$(filter -DFB_ICACHE_TOP=%,$(FB_DESIGN_FLAGS)))
FB_HDR_DEP := $(if $(FB_TOP_HDR),$(firstword $(wildcard $(addsuffix /$(FB_TOP_HDR),$(patsubst -I%,%,$(filter -I%,$(CFLAGS)))))))

doom.elf: $(FB_HDR_DEP) $(if $(MENU_ON),$(GEN_MENU)) greyhound.ld $(GEN_SRAM_LD) $(GEN_ORDER_LD) $(GEN_FABRIC_LD) $(GEN_FDATA_LD) $(GEN_FBSS_LD) $(GEN_LAYOUT) alloca.h $(SRCS) $(wildcard $(COMMON)/*.h $(DOOM_SRC)/*.h)
	$(CC) $(CFLAGS) $(LDFLAGS) -o $@ $(SRCS)
	$(SIZE) $@

# Copy only on change: an unchanged pick doesn't relink.
$(GEN_SRAM_LD): FORCE
	@mkdir -p $(dir $@)
	@cmp -s $(SRAM_TEXT_LD) $@ || cp $(SRAM_TEXT_LD) $@

$(GEN_ORDER_LD): FORCE
	@mkdir -p $(dir $@)
	@cmp -s $(TEXT_ORDER_LD) $@ || cp $(TEXT_ORDER_LD) $@

$(GEN_FABRIC_LD): FORCE
	@mkdir -p $(dir $@)
	@cmp -s $(FABRIC_TEXT_LD) $@ || cp $(FABRIC_TEXT_LD) $@

$(GEN_FDATA_LD): FORCE
	@mkdir -p $(dir $@)
	@cmp -s $(FABRIC_DATA_LD) $@ || cp $(FABRIC_DATA_LD) $@

$(GEN_FBSS_LD): FORCE
	@mkdir -p $(dir $@)
	@cmp -s $(FABRIC_BSS_LD) $@ || cp $(FABRIC_BSS_LD) $@

# Boot menu config (MENU=1): regenerated when a MENU_* variable, the logo or the tool changes.
$(GEN_MENU): FORCE $(MENU_LOGO) $(MENU_CFG_PY) $(COMMON)/menu/menu_colours.h $(COMMON)/menu/menu_colours.py
	@mkdir -p $(dir $@)
	@python3 $(MENU_CFG_PY) $@.tmp $(MENU_CFG_ARGS) > /dev/null
	@cmp -s $@.tmp $@ && rm $@.tmp || mv $@.tmp $@

# Build stamp: any change of TEXT_PAD or the compile/link flags (FRAME_MARK, IRQ_VEC, ...) relinks.
BUILD_STAMP = TEXT_PAD=$(TEXT_PAD) $(CFLAGS) $(LDFLAGS)
$(GEN_LAYOUT): FORCE
	@mkdir -p $(dir $@)
	@echo '$(BUILD_STAMP)' | cmp -s - $@ || echo '$(BUILD_STAMP)' > $@

doom.bin: doom.elf
	$(OBJCOPY) -O binary -R .fabric_text $< $@

# Pmod flash image of the code window (offset 0 = Pmod flash 0); .hex = one byte per line (full-chip tb).
doom-fabric.bin: doom.elf
	$(OBJCOPY) -O binary -j .fabric_text $< $@

doom-fabric.hex: doom-fabric.bin
	python3 $(SDK)/makehex.py $< $@

$(GEN_D_MAIN): $(DOOM_SRC)/riscv/d_main.c tools/shareware_d_main.py
	mkdir -p $(dir $@)
	python3 tools/shareware_d_main.py $< $@ $(IWAD_MODE) $(DOOM_WARP)

$(GEN_V_VIDEO): $(DOOM_SRC)/v_video.c tools/src_rename.py
	mkdir -p $(dir $@)
	python3 tools/src_rename.py $< $@ V_DrawPatch=V_DrawPatchRam V_DrawPatchDirect=V_DrawPatchDirectRam V_CopyRect=V_CopyRectRam

gen/cold_%.c: $(DOOM_SRC)/%.c tools/src_noinline.py Makefile
	mkdir -p $(dir $@)
	python3 tools/src_noinline.py $< $@ $(COLD_$*)

$(GEN_F_WIPE): $(DOOM_SRC)/f_wipe.c tools/src_rename.py
	mkdir -p $(dir $@)
	python3 tools/src_rename.py $< $@ wipe_StartScreen=wipe_StartScreenRam wipe_ScreenWipe=wipe_ScreenWipeRam

$(GEN_PHASE_MAIN): $(GEN_D_MAIN) tools/phase_marks.py
	python3 tools/phase_marks.py $< $@ $(PHASE_MAIN) $(if $(filter 3 4,$(FRAME_MARK)),$(PHASE_MAIN_3))

$(GEN_PHASE_NET): $(DOOM_SRC)/d_net.c tools/phase_marks.py
	mkdir -p $(dir $@)
	python3 tools/phase_marks.py $< $@ $(PHASE_NET) $(if $(filter 3 4,$(FRAME_MARK)),$(PHASE_NET_3))

$(GEN_PHASE_GAME): $(DOOM_SRC)/g_game.c tools/phase_marks.py
	mkdir -p $(dir $@)
	python3 tools/phase_marks.py $< $@ $(PHASE_GAME_3)

$(GEN_PHASE_TICK): $(DOOM_SRC)/p_tick.c tools/phase_marks.py
	mkdir -p $(dir $@)
	python3 tools/phase_marks.py $< $@ $(patsubst %,'%',$(PHASE_TICK_3) $(if $(filter 4,$(FRAME_MARK)),$(PHASE_TICK_4)))

# Stripped WAD: doom1.wad minus sound/music/MIDI lumps (no-sound port) so the
# firmware + WAD image fits the flash (FLASH_SIZE).  Auto-generated from doom1.wad.
ifneq ($(FREEDOOM),)
$(WAD_FILE): $(WAD_SRC) $(GAMES)/tools/wad_subset.py
	mkdir -p $(dir $@)
	python3 $(GAMES)/tools/wad_subset.py --engine $(DOOM_SRC) --mode $(FD_MODE) --maps $(FD_MAPS) \
	  $(if $(filter 1,$(SOUND)),--keep-sfx $(SND_KEEP) --sfx-rate $(FD_SFX_RATE)) $(WAD_SRC) $@
else
$(WAD_FILE): $(WAD_SRC) $(GAMES)/tools/strip_wad.py
	python3 $(GAMES)/tools/strip_wad.py $(if $(filter 1,$(SOUND)),--keep $(SND_KEEP)) $(WAD_SRC) $@
endif

# Pad doom.bin to WAD_FLASH_OFFSET (0x60000 = 384 KB) then append WAD.
# Keep 393216 in sync with WAD_FLASH_OFFSET in greyhound_v1.h.
# Fails the build if the result exceeds the flash (FLASH_SIZE).
WAD_FLASH_OFFSET := $(if $(filter 1,$(SOUND)),$(SND_WAD_OFFSET),393216)
# Image bytes available at IMAGE_BASE below the settings record.
IMAGE_LIMIT      := $(shell echo $$(($(CFG_FLASH_ADDR) - $(IMAGE_BASE))))
doom-full.bin: doom.bin $(WAD_FILE) $(if $(CODE_COPY),doom-fabric.bin)
	@bin_size=$$(stat -c%s doom.bin); \
	 if [ $$bin_size -gt $(WAD_FLASH_OFFSET) ]; then \
	   echo "ERROR: doom.bin ($$bin_size B) exceeds WAD offset $(WAD_FLASH_OFFSET) B"; exit 1; \
	 fi
	cp doom.bin $@.tmp
	truncate -s $(WAD_FLASH_OFFSET) $@.tmp
	cat $(WAD_FILE) >> $@.tmp
	$(if $(CODE_COPY),$(call fabric_append,$@.tmp))
	mv $@.tmp $@
	@img_size=$$(stat -c%s $@); \
	 if [ $$img_size -gt $(IMAGE_LIMIT) ]; then \
	   echo "ERROR: $@ ($$img_size B) exceeds $(IMAGE_LIMIT) B (at $(IMAGE_BASE), flash $(FLASH_SIZE) B, settings sector)"; exit 1; \
	 fi; \
	 echo "doom-full.bin: $$img_size B ($$(du -h $@ | cut -f1)), fits the $(FLASH_SIZE) B flash"

# $(call fabric_append,IMAGE): doom-fabric.bin at FABRIC_LOAD_OFFSET of IMAGE.
fabric_append = full=$$(stat -c%s $(1)); fab=$$(stat -c%s doom-fabric.bin); \
  if [ $$full -gt $(FABRIC_LOAD_OFFSET) ] || [ $$((fab + $(FABRIC_LOAD_OFFSET))) -gt $(IMAGE_LIMIT) ]; then \
    echo "ERROR: $(1) ($$full B) + doom-fabric.bin ($$fab B) don't fit at $(FABRIC_LOAD_OFFSET)"; exit 1; \
  fi; truncate -s $(FABRIC_LOAD_OFFSET) $(1) && cat doom-fabric.bin >> $(1)

# rvsim image of a CODE_LOAD=pmod build: boot flash + the Pmod image at FABRIC_LOAD_OFFSET (rvsim -I
# code_base: the code window reads the image from there). Emulation only, never flashed.
doom-emu.bin: doom-full.bin doom-fabric.bin
	cp doom-full.bin $@.tmp
	$(call fabric_append,$@.tmp)
	mv $@.tmp $@

clean:
	rm -rf doom.elf doom.bin doom-full.bin doom-fabric.bin doom-fabric.hex doom-emu.bin gen

# RP2040 (Pico) flash / boot / UART plumbing lives in ../pico.mk and is shared
# with the hello_world firmware: flash-img, flash-diag, flash-pins, uart-probe,
# console, push-utils, boot.  Doom-specific targets stay below.
#
FLASH_FILE   ?= doom-full.bin
# Doom never sleeps; watch long enough to catch an early I_Error/trap (wfi).
FW_WINDOW_MS ?= 20000
# set-volume writes the record this build's firmware reads (FLASH_SIZE - 4 KB), not pico.mk's chip-end default.
CFG_ADDR     ?= $(CFG_FLASH_ADDR)

include $(SDK)/pico.mk

# Program the combined firmware + WAD image into the SoC's boot flash (FLASH_SIZE)
# (W25Q32JV) via the RP2040.  Programs only; boot with `make fw-probe`.
flash: doom-full.bin flash-img

# Code only: program_flash erases just the sectors doom.bin spans, so the WAD
# at WAD_FLASH_OFFSET survives.  Use after a full `make flash` put the WAD there.
flash-code: doom.bin
	$(MAKE) flash-img FLASH_FILE=doom.bin

# Offline check in the emulator: Doom never sleeps, so a time limit is the pass.
# CODE_STORE=fabric: icache_fb model (FABRIC_ICACHE = size,line,ways,hit,miss) on the code window.
# Reference = "VGA compromise" (VGA fb kept, I$ 4 KB + D$ 4 KB 2-way); f8 (8 KB I$) = 8192,32,1,4,162.
# Designs with their own rvsim defaults (the ISA study's RTL rows): p4dc = I$ 4 KB DM + D$ 4 KB DM write-through, blocking stores.
FABRIC_ICACHE_REF := 4096,32,1,4,162
FABRIC_ICACHE_p4dc := 4096,32,1,4,163
FABRIC_ICACHE_p8d  := 8192,32,1,4,162
# ALIGN_LOG=4 bitstreams (p8dna, p4dcb0a): 32 B fill split at 16 B = +26 clk per fill (I$ miss, D$ fill).
FABRIC_ICACHE_p8dn := 8192,32,1,4,188
FABRIC_ICACHE_p4dcb0 := 4096,32,1,4,189
FABRIC_ICACHE_p8ds := 8192,32,1,4,188
# RD_EVEN bitstreams (p8di = p8dnr + audio_i2s): 32 B fill in two frames (23 + 9 B), kept at the split cost.
FABRIC_ICACHE_p8di := 8192,32,1,4,188
# p8dn2 = p8dnr core on pin plan v2 (FRAME_MARK J3.3): same I$ engine.
FABRIC_ICACHE_p8dn2 := 8192,32,1,4,188
FABRIC_ICACHE_p8di2 := 8192,32,1,4,188
# p8di3 = p8di on pin plan v3 (I2S2 J3, FRAME_MARK J13.1, buttons J13.2/3): same I$ engine.
FABRIC_ICACHE_p8di3 := 8192,32,1,4,188
# p4dp = p8di4f engine with a 4 KB I$ (128 lines; the freed SRAM holds the palette).
FABRIC_ICACHE_p4dp := 4096,32,1,4,188
FABRIC_ICACHE ?= $(or $(FABRIC_ICACHE_$(FABRIC_DESIGN)),$(FABRIC_ICACHE_REF))
EMU_IMAGE    = $(if $(FABRIC),$(if $(CODE_COPY),doom-full.bin,doom-emu.bin),doom-full.bin)
# CODE_LOAD=copy: the code store is the Pmod PSRAM at power-up (rvsim code_base psram: 0xFF) until the boot copy
# fills it, so a build without the copy fails in rvsim too.
FABRIC_EMU_BASE = $(if $(CODE_COPY),psram,$(FABRIC_LOAD_OFFSET))
FABRIC_EMU_OPTS = -I $(FABRIC_ICACHE),$(FABRIC_EMU_BASE) -f $(F_CPU)
EMU_OPTS    ?= $(if $(FABRIC),$(FABRIC_EMU_OPTS))
# DATA_STORE=fabric: rvsim -V window served by the fabric D$ model (emu.mk EMU_FABRIC_DCACHE) on the I$ engine.
FABRIC_DATA_WINDOW := 0x50C00000,0x200000
EMU_FABRIC_DATA ?= $(if $(DATA_FABRIC),$(FABRIC_DATA_WINDOW))
EMU_FABRIC_DCACHE_REF := 4096,32,2,4,wt,2,158,158,25
EMU_FABRIC_DCACHE_p4dc := 4096,32,1,4,wt,0,158,158,25
EMU_FABRIC_DCACHE_p4dcb0 := 4096,32,1,4,wt,0,184,158,25
EMU_FABRIC_DCACHE ?= $(or $(EMU_FABRIC_DCACHE_$(FABRIC_DESIGN)),$(EMU_FABRIC_DCACHE_REF))
EMU_EXPECT   = limit
EMU_MS       = 300000
EMU_FRAME_MS = 10000
EMU_ELF      = doom.elf
EMU_MARK_SYM = I_FinishUpdate
RISCV_EXE_PREFIX = $(CROSS)
include $(SDK)/emu.mk

# Pad input (PAD=1) under rvsim: tools/pad_script.py stream on UART RX (one packet per keepalive, bytes evenly
# spread) from PAD_STREAM_MS on; the PAD_LOG build logs events/states/poll gaps -> $(PAD_EMU_DIR)/console.txt, PASS/FAIL.
#   make pad-emu [<image vars, e.g. the board recipe>]
PAD_SCRIPT_PY    ?= tools/pad_script.py
PAD_EMU_DIR      ?= gen/emu-pad
PAD_EMU_MS       ?= 90000
PAD_STREAM_MS    ?= 20000
PAD_KEEPALIVE_MS := 50
PAD_PACKET_BYTES := 4
PAD_MS_PER_S     := 1000
PAD_BYTE_CYC      = $(shell echo $$(( $(F_CPU) * $(PAD_KEEPALIVE_MS) / $(PAD_MS_PER_S) / $(PAD_PACKET_BYTES) )))
.PHONY: pad-emu
pad-emu:
	mkdir -p gen
	python3 $(PAD_SCRIPT_PY) gen gen/pad_stream.bin
	$(MAKE) emu PAD=1 PAD_LOG=1 EMU_DIR=$(PAD_EMU_DIR) EMU_MS=$(PAD_EMU_MS) \
	  "EMU_OPTS=$(EMU_OPTS) -u gen/pad_stream.bin,$(PAD_BYTE_CYC),$(PAD_STREAM_MS)"
	python3 $(PAD_SCRIPT_PY) check $(PAD_EMU_DIR)/console.txt $(PAD_STREAM_MS) $(if $(filter 1,$(SOUND)),sound)

# Frame timing from FRAME_LOG UART lines (i_video.c; tools/frame_log.py).  Emulator run: build with FRAME_LOG=N,
# run, average the lines over rvsim's window and compare with rvsim's own s/hit.  Silicon: UART TX is dead on the die we tested
# (strobe sink pending); any captured log works: `make frame-log-avg FRAME_LOG_FILE=<log>`.
FRAME_LOG_PY   ?= tools/frame_log.py
FRAME_LOG_FILE ?= $(EMU_DIR)/console.txt
FRAME_LOG_MS   ?= 60000
# Silicon frame time from the strobe: logic analyzer on Pmod J13 pin 1 (+ GND pin 5), sigrok-cli.  Needs a build with
# FRAME_MARK=1 and a bitstream with the strobe register.  LA_DRIVER = sigrok driver of the analyzer (sigrok-cli --scan).
LA_DRIVER   ?=
LA_CHANNEL  ?= D0
LA_RATE     ?= 1m
LA_SECONDS  ?= 60
LA_FILE     ?= $(HOME)/.cache/greyhound/la_frames.vcd
LA_FPS_PY   ?= tools/la_fps.py
.PHONY: la-fps la-fps-avg
la-fps:
	@test -n "$(LA_DRIVER)" || { echo "la-fps: set LA_DRIVER=<sigrok driver> (sigrok-cli --scan)" >&2; exit 1; }
	mkdir -p $(dir $(LA_FILE))
	sigrok-cli -d $(LA_DRIVER) -C $(LA_CHANNEL) --config samplerate=$(LA_RATE) --time $(LA_SECONDS)s -O vcd -o $(LA_FILE)
	python3 $(LA_FPS_PY) avg $(LA_FILE)

la-fps-avg:
	python3 $(LA_FPS_PY) avg $(LA_FILE)

.PHONY: frame-log frame-log-avg
frame-log:
	@test "$(FRAME_LOG)" -ge 1 || { echo "frame-log: set FRAME_LOG=<N frames per line>, e.g. make frame-log FRAME_LOG=1" >&2; exit 1; }
	$(MAKE) emu EMU_MS=$(FRAME_LOG_MS) 2> $(EMU_DIR).rvsim.txt
	python3 $(FRAME_LOG_PY) check $(FRAME_LOG_FILE) $(EMU_DIR).rvsim.txt --fcpu $(F_CPU)

frame-log-avg:
	python3 $(FRAME_LOG_PY) avg $(FRAME_LOG_FILE) --fcpu $(F_CPU)

# ---------------------------------------------------------------------------
# Hot code + data in SRAM: pick functions (xip_miss) and statics (PSRAM cycles) by saved cycles per byte (common/tools/pick_sram_text.py)
#   make sram-text [SRAM_BUDGET=4864] [SRAM_DATA=0]  # profile all-flash build, pick code (+data), rebuild, check -> sram_text.ld
#   make sram-sweep [SRAM_BUDGETS=...]   # s/frame per budget -> $(SRAM_SWEEP_DIR)/summary.txt
#   make pad-sweep [TEXT_PADS=...]       # s/frame per flash code shift (layout noise) -> $(PAD_SWEEP_DIR)
#   make text-layout                     # hot flash functions at XIP cache residues (rvsim trace) -> text_order.ld
#   make code-layout                     # after any code/flag change: sram-text, then text-layout
#   make image-check [FRAMES_REF=...]    # archive image + rvsim s/frame + frames check -> $(CHECK_DIR)
#   make fabric-text                     # CODE_STORE=fabric: code minus boot path -> fabric_text.ld, doom-fabric.{bin,hex}
#   make fabric-layout [CODE_STORE=fabric DATA_STORE=fabric] # fabric builds after any code/flag change: fabric-text, [fabric-data,] SRAM pick
#   make CODE_STORE=fabric emu|frames    # rvsim with the icache_fb model on the code window (doom-emu.bin)
#   make CODE_STORE=fabric CODE_LOAD=copy F_CPU=20000000  # p8d: boot copies the code into the Pmod PSRAM store
# ---------------------------------------------------------------------------
PICK_SRAM      := python3 $(COMMON)/tools/pick_sram_text.py
SRAM_PROF_DIR  ?= gen/sram-prof
SRAM_SWEEP_DIR ?= gen/sram-sweep
SRAM_BUDGET_MAX := 4864
# IRQ_VEC=sram: the table (128 B) and the fabric IRQ handlers (.sram_text.*) come out of the pick budget; the
# rest keeps the stack margin >= 1 KB in the SOUND+FB_RENDER pick (512 B left 952 B).
IRQ_SRAM_RESERVE := $(if $(filter-out 0,$(SND_BLOCK)),768,576)   # SND_BLOCK: asm fast path + block refill
SRAM_BUDGET    ?= $(if $(filter sram,$(IRQ_VEC)),$(shell echo $$(($(SRAM_BUDGET_MAX) - $(IRQ_SRAM_RESERVE)))),$(SRAM_BUDGET_MAX))
# SRAM_DATA=1: pick hot statics too (PSRAM cycles from rvsim -D in DHIST_GRAN byte granules: one per scalar).
SRAM_DATA      ?= 1
DHIST_GRAN     ?= 4
SRAM_BUDGETS   ?= 0 1024 2048 3072 4096 4608 4864 5120
SWEEP_EMU_MS   ?= 600000
# Sub-line shifts of link-order code (a text_order.ld layout re-anchors, so pads can't move it).
# Whole 32 B lines change nothing (direct-mapped, all lines rotate together).
TEXT_PADS      ?= 0 4 8 12 16 20 24 28
PAD_SWEEP_DIR  ?= gen/pad-sweep
CHECK_DIR      ?= gen/check
.PHONY: sram-prof sram-pick sram-check sram-text sram-sweep pad-sweep text-layout text-check code-layout image-check

SRAM_PROF_VARS  = SRAM_TEXT_LD=/dev/null TEXT_ORDER_LD=/dev/null EMU_DIR=$(SRAM_PROF_DIR)
# Fabric code window: SRAM code saves I$ misses + the window hit cost of each fetch.
comma          := ,
FABRIC_HIT      = $(word 4,$(subst $(comma), ,$(FABRIC_ICACHE)))
PICK_ARGS       = --prof $(SRAM_PROF_DIR)/prof_raw.txt --map $(SRAM_PROF_DIR)/doom.map \
  --elf $(SRAM_PROF_DIR)/doom.elf --objdump $(CROSS)objdump --nm $(CROSS)nm \
  $(if $(filter 1,$(SRAM_DATA)),--dhist $(SRAM_PROF_DIR)/dhist.json) \
  $(if $(FABRIC),--cause icache_miss --fetch-hit $(FABRIC_HIT))

# Profile + data histogram with code in flash, data in PSRAM -> $(SRAM_PROF_DIR)/{prof_raw.txt,dhist.json,doom.map,doom.elf}.
sram-prof:
	$(MAKE) doom-full.bin $(EMU_IMAGE) $(RVSIM) $(SRAM_PROF_VARS)
	$(MAKE) profile $(SRAM_PROF_VARS) > $(SRAM_PROF_DIR).profile.log 2>&1 & \
	  $(MAKE) dhist EMU_OPTS="$(EMU_OPTS) -g $(DHIST_GRAN)" $(SRAM_PROF_VARS) > $(SRAM_PROF_DIR).dhist.log 2>&1; d=$$?; \
	  wait $$!; p=$$?; tail -n 2 $(SRAM_PROF_DIR).profile.log $(SRAM_PROF_DIR).dhist.log; test $$p -eq 0 -a $$d -eq 0
	cp $(MAP) doom.elf $(SRAM_PROF_DIR)/

sram-pick:
	$(PICK_SRAM) pick $(PICK_ARGS) --budget $(SRAM_BUDGET) -o $(SRAM_TEXT_LD)

# Every picked section landed in .sram_text.
sram-check: doom.elf
	$(PICK_SRAM) check --map $(MAP) --ld $(GEN_SRAM_LD)

sram-text: sram-prof
	$(MAKE) sram-pick
	$(MAKE) doom-full.bin sram-check

sram-sweep: sram-prof
	mkdir -p $(SRAM_SWEEP_DIR)
	ref=; for b in $(SRAM_BUDGETS); do \
	  ld=$(SRAM_SWEEP_DIR)/sram_text_$$b.ld; dir=$(SRAM_SWEEP_DIR)/emu_$$b; \
	  $(PICK_SRAM) pick $(PICK_ARGS) --budget $$b -o $$ld > $(SRAM_SWEEP_DIR)/pick_$$b.txt && \
	  $(MAKE) emu frames sram-check SRAM_TEXT_LD=$$ld TEXT_ORDER_LD=/dev/null EMU_DIR=$$dir EMU_MS=$(SWEEP_EMU_MS) FRAMES_REF=$$ref \
	    > $(SRAM_SWEEP_DIR)/make_$$b.log 2>&1 || exit 1; \
	  ref=$${ref:-$$dir/frames.txt}; \
	  cp doom.elf $(SRAM_SWEEP_DIR)/doom_$$b.elf; cp doom-full.bin $(SRAM_SWEEP_DIR)/doom-full_$$b.bin; \
	done
	$(PICK_SRAM) summary $(SRAM_SWEEP_DIR) $(SRAM_BUDGETS) | tee $(SRAM_SWEEP_DIR)/summary.txt

# Profile-guided flash layout (common/tools/layout_text.py): run traces of a link-order build (first window trains,
# the others are held out), coordinate descent on hot function start residues, rebuild, check.
LAYOUT_PY      := python3 $(COMMON)/tools/layout_text.py
LAYOUT_DIR     ?= gen/text-layout
LAYOUT_SO      := gen/layout_eval.so
TRACE_STARTS   ?= 300000 450000 540000
TRACE_MS       ?= 60000
LAYOUT_TRACES   = $(foreach s,$(TRACE_STARTS),$(LAYOUT_DIR)/trace_$(s).bin)

# Host test of ../../../common/fab_cfg.c against a fabric_config model (FAB_CFG_BS=<bitstream .h>: real bitstream).
FAB_CFG_TEST := gen/fab_cfg_test
FAB_CFG_BS   ?=
.PHONY: fab-cfg-test
$(FAB_CFG_TEST): tools/fab_cfg_test.c $(COMMON)/fab_cfg.c $(COMMON)/fab_cfg.h
	@mkdir -p $(dir $@)
	$(HOST_CC) -O2 -Wall -Wextra -o $@ $<
fab-cfg-test: $(FAB_CFG_TEST)
	$(FAB_CFG_TEST) $(FAB_CFG_BS)

$(LAYOUT_SO): $(COMMON)/tools/layout_eval.c
	@mkdir -p $(dir $@)
	$(HOST_CC) -O2 -Wall -Wextra -shared -fPIC -o $@ $<

text-layout: $(LAYOUT_SO) $(RVSIM)
	$(MAKE) doom-full.bin TEXT_ORDER_LD=/dev/null
	mkdir -p $(LAYOUT_DIR)
	cp $(MAP) $(LAYOUT_DIR)/doom.map
	for s in $(TRACE_STARTS); do \
	  e=$$((s + $(TRACE_MS))); \
	  $(RVSIM) $(RVSIM_OPTS) -q -t $$e -S $$s -E $$e -R $(LAYOUT_DIR)/trace_$$s.bin $(EMU_IMAGE) 2>/dev/null & \
	done; wait
	$(LAYOUT_PY) opt --map $(LAYOUT_DIR)/doom.map --lib $(LAYOUT_SO) --trace $(firstword $(LAYOUT_TRACES)) \
	  --valid $(wordlist 2,99,$(LAYOUT_TRACES)) -o $(TEXT_ORDER_LD)
	$(MAKE) doom-full.bin text-check

# Every hot function landed at its residue.
text-check: doom.elf
	$(LAYOUT_PY) check --map $(MAP) --ld $(GEN_ORDER_LD)

code-layout:
	$(MAKE) sram-text
	$(MAKE) text-layout

# Fabric code window (CODE_STORE=fabric, tools/fabric_text.py). Boot path = closure of FABRIC_ROOTS, not through
# FABRIC_STOPS (main's calls after fb_init's cache-ready wait); FABRIC_PINS stay in flash (jal from start.S).
FABRIC_PY      := python3 tools/fabric_text.py
FABRIC_ROOTS   ?= _start
FABRIC_STOPS   ?= D_DoomMain fb_selftest fb_clear fbcon_init fbcon_colour printf puts fabric_data_init
FABRIC_PINS    ?= handle_syscall trap_report
# Flash-only, not boot path: fabric_data_init fills the code store (CODE_LOAD=copy) and writes the data window,
# then calls fb_cache_invalidate (tags not valid yet).
FABRIC_FLASH   ?= fabric_data_init fb_cache_invalidate
FABRIC_ARGS     = --objdump $(CROSS)objdump --nm $(CROSS)nm --roots $(FABRIC_ROOTS) --stop $(FABRIC_STOPS) \
  --pin $(FABRIC_PINS) --flash $(FABRIC_FLASH)
FABRIC_DATA_GEN_DIR ?= gen/fabric-data-gen
FABRIC_GEN_DIR ?= gen/fabric-gen
.PHONY: fabric-text fabric-data fabric-layout fabric-check

# List every flash code section except the boot path (build with all code in flash, no SRAM picks: the SRAM
# rule comes first anyway) -> fabric_text.ld.
fabric-text:
	$(MAKE) doom.elf CODE_STORE=fabric FABRIC_TEXT_LD=/dev/null SRAM_TEXT_LD=/dev/null
	mkdir -p $(FABRIC_GEN_DIR)
	cp $(MAP) doom.elf $(FABRIC_GEN_DIR)/
	$(FABRIC_PY) gen $(FABRIC_ARGS) --map $(FABRIC_GEN_DIR)/doom.map --elf $(FABRIC_GEN_DIR)/doom.elf -o $(FABRIC_TEXT_LD)
	$(MAKE) CODE_STORE=fabric DATA_STORE=psram doom-full.bin doom-fabric.hex fabric-check

# PSRAM statics the boot path doesn't touch -> fabric_data.ld + fabric_bss.ld (no SRAM picks: that rule comes first).
fabric-data:
	$(MAKE) doom.elf CODE_STORE=fabric DATA_STORE=fabric FABRIC_DATA_LD=/dev/null FABRIC_BSS_LD=/dev/null \
	  SRAM_TEXT_LD=/dev/null
	mkdir -p $(FABRIC_DATA_GEN_DIR)
	cp $(MAP) doom.elf $(FABRIC_DATA_GEN_DIR)/
	$(FABRIC_PY) gen-data $(FABRIC_ARGS) --map $(FABRIC_DATA_GEN_DIR)/doom.map --elf $(FABRIC_DATA_GEN_DIR)/doom.elf \
	  --data-out fabric_data.ld --bss-out fabric_bss.ld

# After any code/flag change of a fabric build: window lists, then the SRAM pick for it (sram_text_fabric*.ld).
fabric-layout:
	$(MAKE) fabric-text
	$(if $(DATA_FABRIC),$(MAKE) fabric-data)
	$(MAKE) CODE_STORE=fabric DATA_STORE=$(DATA_STORE) sram-text
	$(MAKE) CODE_STORE=fabric DATA_STORE=$(DATA_STORE) fabric-check

# The final boot path reaches no window code (DATA_STORE=fabric: and no window data).
fabric-check: doom.elf
	$(FABRIC_PY) check $(FABRIC_ARGS) --elf doom.elf $(if $(DATA_FABRIC),--data)

# emu and frames run in parallel on the same image.
CHECK_FILES = doom-full.bin doom.elf $(if $(FABRIC),doom-fabric.bin doom-fabric.hex)
image-check: $(CHECK_FILES) $(EMU_IMAGE) $(RVSIM)
	rm -rf $(CHECK_DIR) && mkdir -p $(CHECK_DIR)
	cp $(CHECK_FILES) $(CHECK_DIR)/
	cd $(CHECK_DIR) && sha256sum $(CHECK_FILES) > SHA256SUMS
	$(MAKE) emu EMU_MS=$(SWEEP_EMU_MS) EMU_DIR=$(CHECK_DIR)/emu > $(CHECK_DIR)/emu.log 2>&1 & \
	  $(MAKE) frames EMU_DIR=$(CHECK_DIR)/frames FRAMES_REF=$(FRAMES_REF) > $(CHECK_DIR)/frames.log 2>&1; f=$$?; \
	  wait $$!; e=$$?; grep -h "rvsim: [0-9]* insns\|xip misses\|by cause\|low-water\|s/hit" $(CHECK_DIR)/emu.log; \
	  tail -n 3 $(CHECK_DIR)/frames.log; test $$f -eq 0 -a $$e -eq 0

pad-sweep:
	mkdir -p $(PAD_SWEEP_DIR)
	ref=; for p in $(TEXT_PADS); do \
	  dir=$(PAD_SWEEP_DIR)/emu_$$p; \
	  $(MAKE) emu frames sram-check TEXT_PAD=$$p TEXT_ORDER_LD=/dev/null EMU_DIR=$$dir EMU_MS=$(SWEEP_EMU_MS) FRAMES_REF=$$ref \
	    > $(PAD_SWEEP_DIR)/make_$$p.log 2>&1 || exit 1; \
	  ref=$${ref:-$$dir/frames.txt}; \
	done
	$(PICK_SRAM) summary $(PAD_SWEEP_DIR) $(TEXT_PADS) --label pad | tee $(PAD_SWEEP_DIR)/summary.txt

.PRECIOUS: doom.elf
