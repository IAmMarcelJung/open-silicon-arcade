# Makefile — boot selector + multi-game flash image (8/16 MB boot flash; the 4 MB board keeps one game).
#   make                  # boot_select.bin, SEL_MENU=1: FABulous menu (DOOM / WOLF3D), countdown -> SEL_DEFAULT;
#                         # loads the SEL_DESIGN bitstream and hands it to the game (games built with MENU_EXT=1)
#   make SEL_MENU=0       # no fabric: SEL_DEFAULT game, hold Start at reset -> the other one
#   make combo DOOM_IMG=<Doom image linked at DOOM_BASE> WOLF_IMG=<Wolf3D image linked at WOLF_BASE>
#                         # combo.bin: selector at 0, Wolf3D at WOLF_BASE, Doom at DOOM_BASE, below the record
#   make emu-sel GAME=doom|wolf EMU_OPTS=<game rvsim options>  # rvsim of combo.bin (Start held for the other game)
# Games are built with IMAGE_BASE=<base> FLASH_SIZE=$(FLASH_SIZE) (../Makefile `make combo` does all of it).
TARGET = boot_select
SDK := ../sdk
include $(SDK)/toolchain.mk
include $(SDK)/config.mk

FLASH_SIZE  ?= 8388608
CFG_SECTOR  := 4096
WOLF_BASE   ?= 0x010000
DOOM_BASE   ?= 0x400000
SEL_DEFAULT ?= doom
SEL_OTHER    = $(if $(filter doom,$(SEL_DEFAULT)),wolf,doom)
BASE_doom    = $(DOOM_BASE)
BASE_wolf    = $(WOLF_BASE)
DOOM_IMG    ?=
WOLF_IMG    ?=
# The selector ends below the first game.
SEL_SIZE     = $(shell echo $$(($(WOLF_BASE) < $(DOOM_BASE) ? $(WOLF_BASE) : $(DOOM_BASE))))

BSP_PATH := $(SDK)/bsp
COMMON   := ../../../common
GAMES    := ../../..
include $(COMMON)/handoff.mk

# SEL_MENU=1: the menu (menu.mk: title, colours, countdown, tagline) on the SEL_DESIGN bitstream,
# which both games of the combo must use (pinned header package, as their Makefiles pick it).
SEL_MENU   ?= 1
SEL_DESIGN ?= p8di4f
SEL_PKG_p8di4f := p8di4f-5eea6dc2
COMBO_IDX_doom := 0
COMBO_IDX_wolf := 1
include $(COMMON)/menu/menu.mk
SEL_MENU_ON := $(filter 1,$(SEL_MENU))
$(if $(and $(SEL_MENU_ON),$(if $(SEL_PKG_$(SEL_DESIGN)),,x)),$(error SEL_DESIGN=$(SEL_DESIGN): no pinned package))
MENU_SRCS   := $(if $(SEL_MENU_ON),$(COMMON)/fb.c $(COMMON)/fbcon.c $(COMMON)/fab_cfg.c $(COMMON)/menu/menu.c \
               $(COMMON)/menu/menu_core.c $(COMMON)/menu/menu_load.c)
MENU_CFLAGS := $(if $(SEL_MENU_ON),-DSEL_MENU=1 -DFB_ICACHE_FB -DFB_ICACHE_TOP=icache_fb_$(SEL_DESIGN) \
    -I$(GAMES)/bitstreams/greyhound/$(SEL_PKG_$(SEL_DESIGN)) -DFB_CFG_RETRY=1 -DCFG_SKIP_SAME=1 $(MENU_CFG_FLAGS) \
    -DMENU_DEFAULT=$(COMBO_IDX_$(SEL_DEFAULT)) -DDOOM_BASE=$(DOOM_BASE)UL -DWOLF_BASE=$(WOLF_BASE)UL $(HANDOFF_CFLAGS))

SRCS := $(TARGET).c $(COMMON)/pad_uart.c $(BSP_PATH)/drivers/EF_UART/EF_UART.c $(MENU_SRCS)
CFLAGS := -Os -static -ffunction-sections -fdata-sections -mabi=ilp32 -march=$(RISCV_MARCH) -Wall -Wextra $(RISCV_CFLAGS) \
    -I$(BSP_PATH) -I$(BSP_PATH)/drivers/EF_UART -I$(COMMON) -DF_CPU=$(F_CPU)UL -DBAUDRATE=$(BAUDRATE)UL \
    -DSEL_DEFAULT_BASE=$(BASE_$(SEL_DEFAULT))UL -DSEL_ALT_BASE=$(BASE_$(SEL_OTHER))UL $(MENU_CFLAGS) $(EXTRA_CFLAGS)
LDFLAGS := -Wl,--gc-sections -T $(TARGET).ld -Wl,--defsym=__sel_size=$(SEL_SIZE) -nostartfiles --specs=nano.specs \
    $(if $(SEL_MENU_ON),$(HANDOFF_LDFLAGS))

RVSIM    ?= $(SDK)/tools/rvsim/rvsim
EMU_DIR  ?= emu
EMU_MS   ?= 30000
EMU_OPTS ?=
GAME     ?= $(SEL_DEFAULT)
# PAD_START (../common/pad_uart.h)
SEL_MASK := 0x8
# 160 bytes = ~14 ms of Start at 115200 Bd, inside the listen window
SEL_PKTS := 40
SEL_STREAM = $(EMU_DIR)/start.bin
# One byte per 10 bits at BAUDRATE, from t = 0.
RX_CYC_PER_BYTE = $(shell echo $$(( $(F_CPU) * 10 / $(BAUDRATE) )))
EMU_PAD = $(if $(filter-out $(SEL_DEFAULT),$(GAME)),-u $(SEL_STREAM)$(comma)$(RX_CYC_PER_BYTE))
comma := ,

all: $(TARGET).bin
.PHONY: all combo emu-sel clean FORCE

$(TARGET).elf: $(SRCS) start.S $(TARGET).ld Makefile $(if $(SEL_MENU_ON),$(GEN_MENU))
	$(RISCV_GCC) $(CFLAGS) start.S $(SRCS) -o $@ $(LDFLAGS)
$(TARGET).bin: $(TARGET).elf
	$(RISCV_EXE_PREFIX)objcopy -O binary $< $@

# $(call place,FILE,IMG,BASE): IMG at BASE of FILE (FILE must end at or below BASE).
place = test $$(stat -c%s $(1)) -le $$(($(3))) || { echo "combo: $(1) overlaps $(2) at $(3)"; exit 1; }; \
  truncate -s $$(($(3))) $(1) && cat $(2) >> $(1)
combo: $(TARGET).bin
	@test -f "$(DOOM_IMG)" -a -f "$(WOLF_IMG)" || { echo "combo: set DOOM_IMG and WOLF_IMG"; exit 1; }
	cp $(TARGET).bin combo.bin.tmp
	$(call place,combo.bin.tmp,$(WOLF_IMG),$(WOLF_BASE))
	$(call place,combo.bin.tmp,$(DOOM_IMG),$(DOOM_BASE))
	@test $$(stat -c%s combo.bin.tmp) -le $$(($(FLASH_SIZE) - $(CFG_SECTOR))) || \
	  { echo "combo: image reaches the settings record"; exit 1; }
	mv combo.bin.tmp combo.bin
	@echo "combo.bin: $$(stat -c%s combo.bin) B, wolf @$(WOLF_BASE) doom @$(DOOM_BASE), sha256 $$(sha256sum combo.bin | cut -c1-8)"

FORCE:

$(SEL_STREAM): sel_stream.py
	mkdir -p $(EMU_DIR)
	python3 sel_stream.py $@ $(SEL_MASK) $(SEL_PKTS)

emu-sel: $(if $(filter-out $(SEL_DEFAULT),$(GAME)),$(SEL_STREAM))
	@test -f combo.bin || { echo "emu-sel: make combo first"; exit 1; }
	mkdir -p $(EMU_DIR)
	$(RVSIM) -b $(FLASH_SIZE) -f $(F_CPU) $(EMU_OPTS) -t $(EMU_MS) -F $(EMU_DIR) -p $(EMU_MS) $(EMU_PAD) combo.bin \
	  > $(EMU_DIR)/console.txt; rc=$$?; tail -n 5 $(EMU_DIR)/console.txt; test $$rc -le 1

clean:
	rm -f $(TARGET).elf $(TARGET).bin combo.bin combo.bin.tmp
	rm -rf $(EMU_DIR) gen
