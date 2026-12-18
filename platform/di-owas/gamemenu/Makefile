# SPDX-License-Identifier: Apache-2.0
# DI-OWAS game menu: menu (SPI flash auto-boot image), flash writer and the flash image with the games.
#
#   make menu                 menu/neorv32_exe.bin (NEORV32 bootloader executable, flash offset 0)
#   make flash GAMES="DOOM=../doom/build/doom.bin WOLF3D=../wolf3d/build/wolf3d.bin"
#                             build/flash.img + build/flashwr_payload.bin (flash writer + image, for fast_run.py)
#   make LOGO=fabulous ...    menu logo: common/menu/logos/<LOGO>.png (default di-owas), LOGO= for none
#
# Needs NEORV32_HOME (a neorv32 checkout at 90a4c867, docs/BUILD.md section 8), on the command line, in platform/di-owas/local.mk
# or from `nix develop .#di-owas`.
-include ../local.mk
COMMON  = ../../../common/menu
BUILD   = build
LOGO   ?= di-owas
LOGO_W ?= 224
GAMES  ?=
ifneq ($(NEORV32_HOME),)
export NEORV32_HOME
endif

.PHONY: menu flashwr logo flash clean
menu:
	$(MAKE) -C menu exe
flashwr:
	$(MAKE) -C flashwr bin

logo: $(if $(LOGO),$(BUILD)/logo_$(LOGO).bin)
# logo_ring.py: palette indices for the loading animation of the DI-OWAS logo's dot ring (other logos unchanged)
# logo background = the menu background (common/menu/menu_colours.h)
MENU_BG_RGB222 = $(shell python3 $(COMMON)/menu_colours.py rgb222 bg)
$(BUILD)/logo_%.bin: $(COMMON)/logos/%.png $(COMMON)/mkimg.py tools/logo_ring.py $(COMMON)/menu_colours.h | $(BUILD)
	python3 $(COMMON)/mkimg.py $< $@.raw $(LOGO_W) --dither none --key-bg $(MENU_BG_RGB222) --preview $(BUILD)/logo_$*_preview.png
	python3 tools/logo_ring.py $@.raw $@

flash: menu flashwr logo
	$(if $(GAMES),,$(error GAMES="NAME=image.bin[@load] ..." needed))
	python3 tools/mkflash.py -o $(BUILD) --menu menu/neorv32_exe.bin --writer flashwr/neorv32_raw_exe.bin \
	  $(if $(LOGO),--logo $(BUILD)/logo_$(LOGO).bin) $(GAMES)

$(BUILD):
	mkdir -p $@
clean:
	$(MAKE) -C menu clean_all
	$(MAKE) -C flashwr clean_all
	rm -rf $(BUILD)
