# SPDX-License-Identifier: Apache-2.0
# DI-OWAS Doom: doom_riscv engine ($(DOOM_SRC), the engines/doom_riscv fork, GPL-2.0) + DI-OWAS platform layer.
# Image = code + stripped shareware WAD, loaded into the octal PSRAM at 0x20000000 by the NEORV32 bootloader.
#
#   make                      build/doom_exe.bin (bootloader executable) + build/doom.elf
#   make DOOM_TIMEDEMO=demo1  benchmark build: plays demo1 as fast as possible, prints the time at the end
#   make FRAME_LOG=1          "FT <gametic> <frames> <cycles>" every N frames
#   make FRAME_CRC=35         "FC <gametic> <crc32>" of the frame every N gametics (independent of the speed)
#   make DOOM_VGA=1           display on the eFPGA vga_soft scan-out (Tiny VGA Pmod), off without its ID
#   make DOOM_OPT=1           software speed-ups, same pixels: hot code + data in on-chip SRAM, word-wide
#                             memcpy/memset, word/halfword frame buffer stores, unrolled column loop
#   make DOOM_INPUT=0         no input (default 1: terminal keys + SNES pad packets on UART0 RX, see i_input.c;
#                             fast_run.py --keys --pad. Keys: arrows move, , . strafe, x fire, space use, F5 detail,
#                             - = view size, Esc menu. DOOM_INPUT_LOG=1 prints every key event)
#   make DOOM_DETAIL=1        start in low detail (F5 / Options menu toggle at run time)

RISCV_PREFIX ?= riscv-none-elf-
CC      = $(RISCV_PREFIX)gcc
OBJCOPY = $(RISCV_PREFIX)objcopy
SIZE    = $(RISCV_PREFIX)size
GAMES    := ../../..
# engine sources: the doom_riscv fork (override for reference builds of another engine tree)
DOOM_SRC ?= $(GAMES)/engines/doom_riscv/src
# NEORV32_HOME: neorv32 checkout at 90a4c867 (docs/BUILD.md section 8; command line, platform/di-owas/local.mk or nix)
-include ../local.mk
ifeq ($(NEORV32_HOME),)
$(error set NEORV32_HOME to a neorv32 checkout at 90a4c867 (docs/BUILD.md section 8), e.g. in platform/di-owas/local.mk, or use the flake shell di-owas)
endif
WAD_SRC ?= doom1.wad

MARCH ?= rv32emc_zicsr_zicntr
MABI  ?= ilp32e
OPT   ?= -O2
FRAME_LOG ?= 0
FRAME_CRC ?= 0
DOOM_VGA ?= 0
DOOM_INPUT ?= 1
DOOM_TIMEDEMO ?=
# DOOM_OPT=1 preset (owsim demo1: 0.94 -> 0.35 s/frame, frame CRCs unchanged)
DOOM_OPT ?= 0
ifeq ($(DOOM_OPT),1)
SRAM_TEXT ?= R_DrawColumn R_DrawSpan R_MapPlane R_DrawMaskedColumn memcpy memset R_StoreWallRange R_GetColumn \
             V_DrawPatch R_DrawFuzzColumn W_CacheLumpNum P_DivlineSide R_DrawVisSprite P_CrossBSPNode R_DrawSprite \
             abs R_CheckPlane R_PointInSubsector R_PointOnSide R_ScaleFromGlobalAngle R_PointToAngle R_RenderBSPNode \
             P_CrossSubsector P_BlockLinesIterator R_FindPlane R_DrawPlanes R_DrawColumnLow R_DrawSpanLow R_DrawFuzzColumnLow
SRAM_OBJ  ?= _divdi3.o
SRAM_DATA ?= 2
FASTMEM   ?= 1
OPT_DEFS  ?= -DFAST_SPAN=1 -DFAST_COL=1 -DFAST_COLSRC=24 -DFAST_COLORMAP=1
endif
OPT_DEFS ?=
# On-chip SRAM placement: function names whose code runs from SRAM0 (copied from PSRAM at start), e.g.
# SRAM_TEXT="R_DrawColumn R_DrawSpan memcpy". Empty = everything in PSRAM (default build).
SRAM_TEXT ?=
# libc objects (newlib nano member names, e.g. "memcpy-asm memset") whose .text goes to SRAM0 as well
SRAM_LIBC ?=
# library object files (archive member names, e.g. "_divdi3.o") whose .text goes to SRAM0
SRAM_OBJ ?=
SRAM_DATA ?= 0
# FASTMEM=1: word-wide memcpy/memset (fastmem.S) instead of newlib nano's byte loops
FASTMEM ?= 0

BUILD = build
ELF   = $(BUILD)/doom.elf
BIN   = $(BUILD)/doom.bin
EXE   = $(BUILD)/doom_exe.bin
WAD   = $(BUILD)/doom1.wad
IMAGE_GEN = $(BUILD)/image_gen

# SAVELOAD=0 (default, as on Greyhound): Load / Save Game and the quick save / load keys show a message box and never
# reach the file code (no writable files): the engine's NO_SAVELOAD switch, text in doom_platform.h. 1 = stock.
SAVELOAD ?= 0
CFLAGS = -march=$(MARCH) -mabi=$(MABI) $(OPT) -std=gnu17 -Wall -Wno-incompatible-pointer-types \
         -ffreestanding -fno-pic -fomit-frame-pointer -ffunction-sections -fdata-sections -flto \
         --specs=nano.specs -DNORMALUNIX -DFRAME_LOG=$(FRAME_LOG) -DFRAME_CRC=$(FRAME_CRC) -DDOOM_VGA=$(DOOM_VGA) -DDOOM_INPUT=$(DOOM_INPUT) $(if $(DOOM_INPUT_LOG),-DDOOM_INPUT_LOG=$(DOOM_INPUT_LOG)) -DSRAM_DATA=$(SRAM_DATA) $(OPT_DEFS) \
         $(if $(DOOM_TIMEDEMO),-DDOOM_TIMEDEMO='"$(DOOM_TIMEDEMO)"') \
         $(if $(DOOM_DETAIL),-DDOOM_DETAIL=$(DOOM_DETAIL)) $(if $(DOOM_SCREENBLOCKS),-DDOOM_SCREENBLOCKS=$(DOOM_SCREENBLOCKS)) -I. -I$(DOOM_SRC) -I$(GAMES)/common -include doom_platform.h -DRENDER_ALL_ROWS -DLOW_DETAIL_PAIR=1 -DMENU_DETAIL=1 $(if $(filter 0,$(SAVELOAD)),-DNO_SAVELOAD) $(EXTRA_CFLAGS)
# GCC selects the rv32ec multilib (no M) for "rv32emc_zicsr_zicntr": link libc/libgcc of rv32em instead
MULTI_MARCH ?= rv32em
LIBDIRS = $(dir $(shell $(CC) -march=$(MULTI_MARCH) -mabi=$(MABI) -print-libgcc-file-name)) \
          $(dir $(shell $(CC) -march=$(MULTI_MARCH) -mabi=$(MABI) --specs=nano.specs -print-file-name=libc_nano.a))
LDFLAGS = $(addprefix -L,$(LIBDIRS)) -L$(BUILD) -nostartfiles -Wl,-T,doom.ld -Wl,--gc-sections -Wl,-Map,$(BUILD)/doom.map -Wl,--no-warn-rwx-segments

include $(DOOM_SRC)/sources.mk
SOURCES_doom := $(filter-out d_main.c s_sound.c,$(SOURCES_doom))
SRCS = $(addprefix $(DOOM_SRC)/,$(SOURCES_doom)) $(BUILD)/d_main.c boot_progress.c $(addprefix $(DOOM_SRC)/riscv/,s_sound.c i_net.c i_sound.c) i_input.c \
       $(GAMES)/common/doom/pad_doom.c ../uart_input.c ../owas.c $(GAMES)/common/libc_rofs.c $(GAMES)/common/menu/menu_load.c \
       i_main.c i_system.c i_video.c libc_backend.c ../start.S wad.S
ifeq ($(FASTMEM),1)
SRCS += fastmem.S
endif

.PHONY: all clean FORCE
all: $(EXE)

$(BUILD):
	mkdir -p $@

$(WAD): $(WAD_SRC) $(GAMES)/tools/strip_wad.py | $(BUILD)
	python3 $(GAMES)/tools/strip_wad.py $< $@

# d_main.c: the engine's riscv/d_main.c opening the shareware WAD (generator of the Greyhound port)
$(BUILD)/d_main.c: $(DOOM_SRC)/riscv/d_main.c $(GAMES)/platform/greyhound/doom/tools/shareware_d_main.py | $(BUILD)
	python3 $(GAMES)/platform/greyhound/doom/tools/shareware_d_main.py $< $@ shareware

# regenerated only when SRAM_TEXT changes
$(BUILD)/sram_text.ld: FORCE | $(BUILD)
	@printf '%s\n' $(foreach f,$(SRAM_TEXT),"*(.text.$(f) .text.$(f).*)") $(foreach f,$(SRAM_LIBC),"*libc_a-$(f).o(.text .text.*)") $(foreach f,$(SRAM_OBJ),"*$(f)(.text .text.*)") | grep -v '^$$' > $@.tmp || true
	@cmp -s $@.tmp $@ && rm $@.tmp || mv $@.tmp $@

$(ELF): $(SRCS) doom.ld ../start.S owas_doom.h doom_platform.h $(WAD) Makefile $(BUILD)/sram_text.ld | $(BUILD)
	$(CC) $(CFLAGS) -DWAD_FILE='"$(WAD)"' $(LDFLAGS) -o $@ $(SRCS)
	$(SIZE) $@

$(BIN): $(ELF)
	$(OBJCOPY) -O binary $< $@

$(IMAGE_GEN): $(NEORV32_HOME)/sw/image_gen/image_gen.c | $(BUILD)
	cc -O2 $< -o $@

$(EXE): $(BIN) $(IMAGE_GEN)
	$(IMAGE_GEN) -t exe -b 0x20000000 -i $< -o $@
	ls -l $@

clean:
	rm -rf $(BUILD)
