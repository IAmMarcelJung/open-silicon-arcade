# Makefile — Doom for the gf180 lean SoC (nb core + nb_seq + gf_periph on the gf180mcu FABulous fabric, RTL in
# bitstreams/gf180/doom_dec-*/rtl). The HeiChips ExoTiny build (platform/heichips/doom/doom.mk: same RV32I, ExoTiny
# memory map, soft multiply, singletics) with this board's LCD layer: byte-wide LCD SPI, D/C on gpo, console on the
# debug SPI.
#   make [PAL=1]         # doom-full.bin = code at 0 + doom1-min.wad (the HeiChips doom1.wad, stripped)
#   PAL=1                # gf_periph palette port (default): pixel = palette index byte, the SoC sends RGB565
#   PAL=0                # no palette port: RGB565 looked up in software, 2 SPI bytes per pixel
#   MARCH=rv32i_zmmul    # nb core with the Zmmul unit (default): the engine's FixedMul = mul/mulh, text_layout.ld
#   MARCH=rv32i          # nb core without multiplier: soft multiply (soft_math.c), text_layout_rv32i.ld
#   VIDEO_SCALE=2        # 2x pixel doubling (default): 160x120 shown -> 320x240 = the whole LCD; 1 = 160x120
#   VIDEO_FULL=0         # 100 shown rows (160x100, x2 = 320x200 centred) instead of 120
#   VIDEO_BAR_FULL=1     # status bar 320x32, each pixel once (default with VIDEO_SCALE=2); 0 = doubled like the view
#   FULLRES=0            # view detail (default 0 = low detail, 160 columns); 1 = high detail: all 320 columns, shown
#                        # rows doubled (+37 % Mclk/frame); 2 = full res, slowest: + all 200 rows, 320x200 1:1 (+60 %)
#   VIDEO_PIC_FULL=1     # title/intermission/finale (not GS_LEVEL) at 320x200 stretched to 320x240 (default with
#                        # VIDEO_SCALE=2 + VIDEO_FULL=1, FULLRES 0/1; FULLRES=2 sends those 1:1 already); 0 = like the view
#   FPS=1                # fps levers, same LCD image (default; 0 = all off). Each alone: VIDEO_ROWASM (LCD row senders in
#                        # asm, loads in the SPI gaps), ST_NUM_SKIP (status numbers drawn only on change),
#                        # VIDEO_BAR_SKIP (status bar sent only when changed), SLOPEDIV_SHIFT (SlopeDiv without divide),
#                        # VIDEO_BORDER_SKIP (view border sent only when changed; FULLRES 0/1)
#   VIDEO_HUD_FULL=1     # HUD message rows (top border, screenblocks <= 9) at all 320 columns while a message is shown
#                        # (default with FULLRES=0; sharper text, rest of the image unchanged)
#   make emu [EMU_MS=]   # rvsim -xg (ExoTiny timing, gf180 periph decoded): frames in emu/ (not nb core cycles)
#   make text-layout     # hot functions at nb I$ residues (2 KB direct-mapped, 16 B lines) -> this MARCH's layout
#   TEXT_LAYOUT=/dev/null  # link order
# Every link fails on div/rem insns (the nb core has no divide) and on code past the I$-cached 256 KB (CODE_LIMIT).
HC        := ../../heichips/doom/
PAL       ?= 1
MARCH     ?= rv32i_zmmul
F_CPU     ?= 10000000
VIDEO_SCALE ?= 2
VIDEO_BAR_FULL ?= $(if $(filter 2,$(VIDEO_SCALE)),1,0)
FULLRES ?= 0
VIDEO_FULL ?= 1
VIDEO_PIC_FULL ?= $(if $(and $(filter 2,$(VIDEO_SCALE)),$(filter 1,$(VIDEO_FULL)),$(filter-out 2,$(FULLRES))),1,0)
FPS ?= 1
VIDEO_ROWASM ?= $(FPS)
ST_NUM_SKIP ?= $(FPS)
VIDEO_BAR_SKIP ?= $(FPS)
SLOPEDIV_SHIFT ?= $(FPS)
VIDEO_BORDER_SKIP ?= $(if $(filter 2,$(FULLRES)),0,$(FPS))
VIDEO_HUD_FULL ?= $(if $(filter 0,$(FULLRES)),1,0)
FPS_DEFS := -DVIDEO_ROWASM=$(VIDEO_ROWASM) -DST_NUM_SKIP=$(ST_NUM_SKIP) -DVIDEO_BAR_SKIP=$(VIDEO_BAR_SKIP) \
    -DSLOPEDIV_SHIFT=$(SLOPEDIV_SHIFT) -DVIDEO_BORDER_SKIP=$(VIDEO_BORDER_SKIP) -DVIDEO_HUD_FULL=$(VIDEO_HUD_FULL)
FULLRES_DEFS_0 :=
FULLRES_DEFS_1 := -DRENDER_HIGH_DETAIL -DRENDER_FULL_COLS -DVIDEO_HIRES=1
FULLRES_DEFS_2 := -DRENDER_HIGH_DETAIL -DRENDER_FULL_COLS -DRENDER_ALL_ROWS -DVIDEO_HIRES=2
override EXO_TIME := 0
override EXO_CCX  := 0
FIXEDMUL_rv32i_zmmul := 0
FIXEDMUL_rv32i       := 1
LAYOUT_rv32i_zmmul   := text_layout.ld
LAYOUT_rv32i         := text_layout_rv32i.ld
$(if $(LAYOUT_$(MARCH)),,$(error MARCH=$(MARCH): use rv32i_zmmul or rv32i))
override FIXEDMUL_EXTERN := $(FIXEDMUL_$(MARCH))
CODE_LIMIT := 0x40000
BOARD_INC := -I$(HC)
BOARD_DEFS := -DGF180_PAL=$(PAL) -DBOARD_CONSOLE=1 '-DBOARD_NAME="GF180"' $(FULLRES_DEFS_$(FULLRES)) \
    -DVIDEO_PIC_FULL=$(VIDEO_PIC_FULL) $(FPS_DEFS)
CFG_EXTRA := _pal$(PAL)_fr$(FULLRES)_pf$(VIDEO_PIC_FULL)_fps$(VIDEO_ROWASM)$(ST_NUM_SKIP)$(VIDEO_BAR_SKIP)$(SLOPEDIV_SHIFT)$(VIDEO_BORDER_SKIP)$(VIDEO_HUD_FULL)
VIDEO_SRC := $(HC)i_video.c
LCD_SRC   := lcd.c
EMU_MAP   := -xg
LAYOUT_OUT := $(LAYOUT_$(MARCH))
TEXT_LAYOUT ?= $(if $(wildcard $(LAYOUT_OUT)),$(LAYOUT_OUT),/dev/null)
LAYOUT_GEOM := --line-bytes 16 --lines 128 --no-prefetch
LAYOUT_STEP ?= 16
include $(HC)doom.mk
