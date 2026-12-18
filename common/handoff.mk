# handoff.mk — multi-game flash (boot_select + games linked at IMAGE_BASE): the warm-restart records sit at fixed
# SRAM addresses that the selector and every game agree on (each image has its own SRAM layout otherwise).
# The top HANDOFF_RESERVE bytes of SRAM are kept off the stack (linker scripts: __stack_end - __sram_reserve, and an
# ASSERT that __stack_end <= __handoff_base; both PROVIDEd for single-image builds; never DEFINED(): a --defsym
# lands after the script's assignments):
#   +0  fab_cfg_handoff[3]  {magic, bitstream hash, ~hash} (fab_cfg.h, CFG_SKIP_SAME)
#   +12 menu_return_flag    "QUIT": the menu waits for a press (menu.h menu_mark_return)
# Include it, then add HANDOFF_CFLAGS / HANDOFF_LDFLAGS to a build that is part of a multi-game flash.
SRAM_END        := 0x10002000
HANDOFF_RESERVE := 32
HANDOFF_CFG_OFS := 0
HANDOFF_RET_OFS := 12
HANDOFF_BASE    := $(shell printf '0x%08X' $$(($(SRAM_END) - $(HANDOFF_RESERVE))))
HANDOFF_CFLAGS  := -DHANDOFF_FIXED=1
HANDOFF_LDFLAGS := -Wl,--defsym=__sram_reserve=$(HANDOFF_RESERVE) -Wl,--defsym=__handoff_base=$(HANDOFF_BASE) \
                   -Wl,--defsym=fab_cfg_handoff=$(shell printf '0x%08X' $$(($(HANDOFF_BASE) + $(HANDOFF_CFG_OFS)))) \
                   -Wl,--defsym=menu_return_flag=$(shell printf '0x%08X' $$(($(HANDOFF_BASE) + $(HANDOFF_RET_OFS))))
