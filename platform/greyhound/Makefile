# Makefile — one command per game: build its board-default full image, flash it, boot.
#   make play-doom   # doom/: make board-default -> doom-full.bin
#   make play-wolf [WOLF_WIRING=v3|v4-d1pal|v4-p8di4f|v4-p4dp|v4-p8dpn|v4h-d1|v4h-t5]   # wolf3d/: make board -> wolf3d-full.bin
#   make combo [COMBO_FLASH=8388608]   # bigger boot flash: boot_select/combo.bin = selector + both board defaults
#   make combo-menu [COMBO_FLASH=16777216]   # same with the FABulous menu: TinyVGA p8di4f, games MENU_EXT=1
# Each image starts at flash 0 and must end below the settings record (CFG_ADDR, common/CONFIG.md);
# program_flash rewrites only the sectors an image covers, so the record survives.
# Flashing cuts the SoC supplies (relay, sdk/pico.mk soc-off/soc-on). Local overrides go in local.mk (untracked).
-include local.mk

CFG_ADDR ?= 0x3FF000
DOOM_DIR ?= doom
DOOM_IMG ?= doom-full.bin
WOLF_DIR ?= wolf3d
WOLF_IMG ?= wolf3d-full.bin
WOLF_WIRING ?=
SHA_LEN  := 8

.PHONY: play-doom play-wolf combo combo-menu

# $(1) game, $(2) dir, $(3) image in $(2), $(4) extra make args (boot clock): end check, flash, boot.
define play
	@size=$$(stat -c %s $(2)/$(3)); test $$size -le $$(($(CFG_ADDR))) || \
	  { echo "$(1): $(3) ($$size B) reaches the settings record at $(CFG_ADDR)"; exit 1; }
	@echo "PLAY $(1): $(2)/$(3) sha256 $$(sha256sum $(2)/$(3) | cut -c1-$(SHA_LEN))"
	$(MAKE) -C $(2) soc-off flash-img soc-on boot FLASH_FILE=$(3) $(4)
	@echo "PLAY $(1): booted $(3) sha256 $$(sha256sum $(2)/$(3) | cut -c1-$(SHA_LEN))"
endef

play-doom:
	$(MAKE) -C $(DOOM_DIR) board-default
	$(call play,doom,$(DOOM_DIR),$(DOOM_IMG))

play-wolf:
	$(MAKE) -C $(WOLF_DIR) board $(if $(WOLF_WIRING),BOARD_WIRING=$(WOLF_WIRING))
	$(call play,wolf3d,$(WOLF_DIR),$(WOLF_IMG),$(if $(WOLF_WIRING),BOARD_WIRING=$(WOLF_WIRING)))

# Multi-game flash (boot_select/Makefile): each game linked at its base, selector at 0, record at the flash end.
COMBO_FLASH ?= 8388608
WOLF_BASE   ?= 0x010000
DOOM_BASE   ?= 0x400000
COMBO_VARS   = FLASH_SIZE=$(COMBO_FLASH) WOLF_BASE=$(WOLF_BASE) DOOM_BASE=$(DOOM_BASE)
combo:
	$(MAKE) -C $(DOOM_DIR) board-default IMAGE_BASE=$(DOOM_BASE) FLASH_SIZE=$(COMBO_FLASH)
	$(MAKE) -C $(WOLF_DIR) board IMAGE_BASE=$(WOLF_BASE) FLASH_SIZE=$(COMBO_FLASH) $(if $(WOLF_WIRING),BOARD_WIRING=$(WOLF_WIRING))
	$(MAKE) -C boot_select combo $(COMBO_VARS) SEL_MENU=0 DOOM_IMG=$(abspath $(DOOM_DIR)/$(DOOM_IMG)) WOLF_IMG=$(abspath $(WOLF_DIR)/$(WOLF_IMG))

# Menu combo: the selector loads the p8di4f bitstream once and shows the menu; both games keep it (MENU_EXT=1).
DOOM_MENU_VARS = CODE_STORE=fabric CODE_LOAD=copy FRAME_MARK=1 SOUND=1 AUDIO_NXT=1 AUDIO_OUT=i2s IRQ_VEC=sram \
                 SND_LAYOUT=c FB_RENDER=1 FB_READS=0 PSRAM_FREAD=1 WAD_FAB=8 FB_CFG_RETRY=1 FB_CFG_HOLD_MS=0 \
                 FABRIC_DESIGN=p8di4f PAD=1 MENU_EXT=1
combo-menu: COMBO_FLASH = 16777216
combo-menu:
	$(MAKE) -C $(DOOM_DIR) clean
	$(MAKE) -C $(DOOM_DIR) $(DOOM_IMG) $(DOOM_MENU_VARS) IMAGE_BASE=$(DOOM_BASE) FLASH_SIZE=$(COMBO_FLASH)
	$(MAKE) -C $(WOLF_DIR) board BOARD_WIRING=v4-p8di4f MENU_EXT=1 IMAGE_BASE=$(WOLF_BASE) FLASH_SIZE=$(COMBO_FLASH)
	$(MAKE) -C boot_select combo $(COMBO_VARS) SEL_MENU=1 DOOM_IMG=$(abspath $(DOOM_DIR)/$(DOOM_IMG)) WOLF_IMG=$(abspath $(WOLF_DIR)/$(WOLF_IMG))
