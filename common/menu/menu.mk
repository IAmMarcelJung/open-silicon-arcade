# SPDX-License-Identifier: Apache-2.0
# menu.mk — boot menu config for builds that link common/menu/menu.c (boot_select SEL_MENU=1, Wolf3D MENU_EXT=1;
# Doom's Makefile has the same MENU_* variables): gen/menu_cfg.h from the MENU_* variables (menu_cfg.py).
# Set COMMON first. Adds MENU_CFG_FLAGS (include paths) and the $(GEN_MENU) rule.
MENU_TITLE     ?= GREYHOUND - IHP SG13G2
# Colours: common/menu/menu_colours.h (all platforms); MENU_BG / MENU_FG / MENU_HI = RRGGBB only to try others.
MENU_TIMEOUT_S ?= 5
MENU_TAGLINE_FONT ?= sans10
GEN_MENU       := gen/menu_cfg.h
MENU_CFG_PY    := $(COMMON)/menu/menu_cfg.py
MENU_CFG_ARGS   = $(if $(MENU_BG),--bg $(MENU_BG)) $(if $(MENU_FG),--fg $(MENU_FG)) $(if $(MENU_HI),--hi $(MENU_HI)) --timeout $(MENU_TIMEOUT_S) --title "$(MENU_TITLE)" \
                  --tagline-font $(MENU_TAGLINE_FONT)
MENU_CFG_FLAGS := -Igen -I$(COMMON)/menu

# Regenerated when a MENU_* variable changes (written only on change: no relink otherwise). Not the default goal.
MENU_MK_GOAL := $(.DEFAULT_GOAL)
$(GEN_MENU): FORCE $(MENU_CFG_PY) $(COMMON)/menu/menu_colours.h $(COMMON)/menu/menu_colours.py
	@mkdir -p $(dir $@)
	@python3 $(MENU_CFG_PY) $@.tmp $(MENU_CFG_ARGS) > /dev/null
	@cmp -s $@.tmp $@ && rm $@.tmp || mv $@.tmp $@
.DEFAULT_GOAL := $(MENU_MK_GOAL)
