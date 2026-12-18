# SPDX-License-Identifier: Apache-2.0
# DI-OWAS Wolfenstein 3D: Wolf4SDL (engines/wolf4sdl fork, id Software's Wolf3D source, GPL-2.0-or-later)
# with the parts of the Greyhound Wolf3D port it shares (platform/greyhound/wolf3d: SDL subset sdl/, page manager
# id_pm_flash.cpp, silent sd_null.cpp, compat.h, fb_view.h, data tools), plus the DI-OWAS platform layer (start.S,
# wolf.ld, libc_backend.c, sdl_shim.cpp, wolf_input.cpp).
# Image = code + data pack (shareware *.WL1), loaded into the octal PSRAM at 0x20000000; stack in SRAM1.
#
#   make                  build/wolf3d_exe.bin (bootloader executable), build/wolf3d.bin (raw, fast_run.py)
#   make FRAME_LOG=50     "FT <frame> <frames> <cycles>" every 50 shown frames
#   make FRAME_CRC=10     "FC <frame> <crc32>" of the shown frame every 10 frames
#   make DEMOTEST=1       skip the title/credits/high-score pages: straight into the demos
#   make DEMO_NOWAIT=1    demos without the 4-tic wait per frame (measurement: frames uncapped)
#   make WOLF_INPUT=0     no input (default 1: terminal keys + SNES pad packets on UART0 RX, wolf_input.cpp)
#   make WOLF_DETAIL=1    start in low detail (F5 in the game toggles: 2-pixel columns, half the rays)
#   make WOLF_VGA=0       no display code (default 1: vga_soft scan-out, off without its ID)
# Game data: the shareware v1.4 *.WL1 files in WL1_DIR (default data/, not in git).

RISCV_PREFIX ?= riscv-none-elf-
CC      = $(RISCV_PREFIX)gcc
CXX     = $(RISCV_PREFIX)g++
OBJCOPY = $(RISCV_PREFIX)objcopy
SIZE    = $(RISCV_PREFIX)size
GAMES    := ../../..
WOLF     ?= $(GAMES)/engines/wolf4sdl
GW       := $(GAMES)/platform/greyhound/wolf3d
COMMON   := $(GAMES)/common
WOLF_UNUSED := id_pm.cpp id_sd.cpp sdl_winmain.cpp
WL1_DIR  ?= data
# NEORV32_HOME: neorv32 checkout at 90a4c867 (docs/BUILD.md section 8; command line, platform/di-owas/local.mk or nix)
-include ../local.mk
ifeq ($(NEORV32_HOME),)
$(error set NEORV32_HOME to a neorv32 checkout at 90a4c867 (docs/BUILD.md section 8), e.g. in platform/di-owas/local.mk, or use the flake shell di-owas)
endif

MARCH ?= rv32emc_zicsr_zicntr
MABI  ?= ilp32e
OPT   ?= -O2
FRAME_LOG ?= 0
FRAME_CRC ?= 0
# LOADING_PROFILE=1: "LE <cycle>" lines of the loading events (sign-on fill table, loading_pct.h; see sdl_shim.cpp)
LOADING_PROFILE ?= 0
WOLF_INPUT ?= 1
WOLF_VGA ?= 1
DEMOTEST ?= 0
DEMO_NOWAIT ?= 0
# Low detail (F5 in the game toggles; 2-pixel columns, half the rays). WOLF_DETAIL=1: start in low detail.
LOWDETAIL ?= 1
WOLF_DETAIL ?= 0
# WOLF_OPT=1 preset (owsim demos, frames 20..300: 0.567 -> 0.200 s/frame, frame CRCs unchanged): hot code + scalars
# in SRAM0 (sram_opt.ld, Greyhound pick), run-length posts for tall walls, SRAM texture column copy
WOLF_OPT ?= 0
ifeq ($(WOLF_OPT),1)
SRAM_TEXT_LD ?= sram_opt.ld
FASTPOST ?= 1
OPT_DEFS ?= -DFASTPOST_MIN=128 -DCOLCOPY_MIN=24
endif
OPT_DEFS ?=
# FB_VIEW=1: Greyhound strip renderer: the 3D view is composed in FBV_STRIP_W-column strips on the stack (SRAM1)
# and written to screenBuffer as words (fb.h); same pixels as FB_VIEW=0
FB_VIEW ?= 0
# FASTPOST=1: run-length wall post scaler (wl_draw.cpp ScalePost, same pixels)
FASTPOST ?= 0
FBV_STRIP_W ?= 8
# On-chip SRAM placement: input section patterns (one per line) for SRAM0, e.g. "*(.text._Z10AsmRefreshv)".
SRAM_TEXT_LD ?= /dev/null
FASTMEM ?= 1

BUILD = build
OBJ   = $(BUILD)/obj
ELF   = $(BUILD)/wolf3d.elf
BIN   = $(BUILD)/wolf3d.bin
EXE   = $(BUILD)/wolf3d_exe.bin
PAK   = $(BUILD)/data.pak
IMAGE_GEN = $(BUILD)/image_gen

DEFS = -DF_CPU=50000000UL -DFRAME_LOG=$(FRAME_LOG) -DFRAME_CRC=$(FRAME_CRC) -DWOLF_INPUT=$(WOLF_INPUT) $(if $(WOLF_INPUT_LOG),-DWOLF_INPUT_LOG=$(WOLF_INPUT_LOG)) \
       -DWOLF_VGA=$(WOLF_VGA) -DPAD=1 -DSTATOBJ_ALIGN=4 -DCTRLPANEL_FLAG=1 -DRAY_STEP=1 -DFB_VIEW=$(FB_VIEW) -DFBV_MODE=2 -DFBV_STRIP_W=$(FBV_STRIP_W) -DFASTPOST=$(FASTPOST) -DLOWDETAIL=$(LOWDETAIL) -DWOLF_DETAIL=$(WOLF_DETAIL) \
       -DFASTPOST_PITCH=$(if $(filter 1,$(FB_VIEW)),$(FBV_STRIP_W),320) -DDATADIR=\"\" \
       $(if $(filter 1,$(DEMOTEST)),-DDEMOTEST) $(if $(filter 1,$(DEMO_NOWAIT)),-DDEMO_NOWAIT) $(OPT_DEFS) \
       $(if $(filter 1,$(LOADING_PROFILE)),-DLOADING_PROFILE=1)
COMMON_FLAGS = -march=$(MARCH) -mabi=$(MABI) $(OPT) -fno-pic -fomit-frame-pointer -ffunction-sections -fdata-sections \
       -flto --specs=nano.specs $(DEFS) -I. -I$(GW) -I$(GW)/sdl -I$(WOLF) -I$(COMMON) $(EXTRA_CFLAGS)
CFLAGS   = $(COMMON_FLAGS) -std=gnu17 -Wall -ffreestanding
CXXFLAGS = $(COMMON_FLAGS) -std=gnu++11 -fno-exceptions -fno-rtti -fno-threadsafe-statics -fno-use-cxa-atexit \
       -Wno-write-strings -Wno-narrowing -include compat.h
# GCC selects the rv32ec multilib (no M) for "rv32emc_zicsr_zicntr": link libc/libgcc of rv32em instead
MULTI_MARCH ?= rv32em
LIBDIRS = $(dir $(shell $(CC) -march=$(MULTI_MARCH) -mabi=$(MABI) -print-libgcc-file-name)) \
          $(dir $(shell $(CC) -march=$(MULTI_MARCH) -mabi=$(MABI) --specs=nano.specs -print-file-name=libc_nano.a))
LDFLAGS = -march=$(MARCH) -mabi=$(MABI) $(OPT) -flto -ffunction-sections -fdata-sections --specs=nano.specs -nostartfiles $(addprefix -L,$(LIBDIRS)) \
          -L$(BUILD) -Wl,-T,wolf.ld -Wl,--gc-sections -Wl,-Map,$(BUILD)/wolf3d.map -Wl,--no-warn-rwx-segments \
          -Wl,--wrap=tan,--wrap=atan,--wrap=sinf   # loading events from the init's table math (wolf_loading.cpp)

WOLF_SRCS := $(filter-out $(addprefix $(WOLF)/,$(WOLF_UNUSED)),$(wildcard $(WOLF)/*.cpp))
PLAT_CXX  := sdl_shim.cpp wolf_input.cpp sd_null.cpp id_pm_flash.cpp wolf_loading.cpp
PLAT_C    := libc_backend.c uart_input.c owas.c libc_rofs.c menu_load.c
PLAT_S    := start.S $(if $(filter 1,$(FASTMEM)),fastmem.S)
OBJS := $(patsubst %.cpp,$(OBJ)/%.o,$(notdir $(WOLF_SRCS) $(PLAT_CXX))) $(patsubst %.c,$(OBJ)/%.o,$(PLAT_C)) \
        $(patsubst %.S,$(OBJ)/%.o,$(PLAT_S)) $(OBJ)/data.o
DATA_FILES := VSWAP AUDIOHED AUDIOT GAMEMAPS MAPHEAD VGADICT VGAGRAPH VGAHEAD

vpath %.cpp $(WOLF) . $(GW) $(COMMON)/wolf3d
vpath %.c . .. $(COMMON) $(COMMON)/menu   # uart_input.c, owas.c: ../ (both games); libc_rofs.c, menu_load.c: common/
vpath %.S . .. ../doom     # start.S: ../ (both games), fastmem.S: shared with Doom

.PHONY: all clean FORCE
all: $(EXE)

$(BUILD) $(OBJ):
	mkdir -p $@

# rebuild everything when the flags change
$(BUILD)/flags.txt: FORCE | $(BUILD)
	@echo '$(CXXFLAGS) $(CFLAGS) $(LDFLAGS)' | cmp -s - $@ || echo '$(CXXFLAGS) $(CFLAGS) $(LDFLAGS)' > $@

$(BUILD)/sram_text.ld: FORCE | $(BUILD)
	@cmp -s $(SRAM_TEXT_LD) $@ || cp $(SRAM_TEXT_LD) $@

$(OBJ)/%.o: %.cpp $(wildcard *.h $(GW)/*.h $(GW)/sdl/*.h $(WOLF)/*.h) $(BUILD)/flags.txt | $(OBJ)
	$(CXX) $(CXXFLAGS) -c -o $@ $<
$(OBJ)/%.o: %.c owas_wolf.h $(BUILD)/flags.txt | $(OBJ)
	$(CC) $(CFLAGS) -c -o $@ $<
$(OBJ)/start.o: CFLAGS += -DSTART_INIT_ARRAY=1   # C++ static constructors
$(OBJ)/libc_rofs.o: CFLAGS += -DROFS_EVENT=1    # file opens / reads are loading events (libc_backend.c)
$(OBJ)/%.o: %.S $(BUILD)/flags.txt | $(OBJ)
	$(CC) $(CFLAGS) -c -o $@ $<
$(OBJ)/data.o: data.S $(PAK) | $(OBJ)
	$(CC) $(CFLAGS) -DPAK_FILE='"$(PAK)"' -c -o $@ $<

$(BUILD)/vswap.wl1: $(WL1_DIR)/VSWAP.WL1 $(GW)/tools/vswap_flash.py | $(BUILD)
	python3 $(GW)/tools/vswap_flash.py $< $@

$(PAK): $(BUILD)/vswap.wl1 $(addprefix $(WL1_DIR)/,$(addsuffix .WL1,$(filter-out VSWAP,$(DATA_FILES)))) $(GW)/tools/mkpak.py
	python3 $(GW)/tools/mkpak.py $@ $(filter-out $(GW)/tools/mkpak.py,$^)

$(ELF): $(OBJS) wolf.ld $(BUILD)/sram_text.ld
	$(CXX) $(LDFLAGS) -o $@ $(OBJS)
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
