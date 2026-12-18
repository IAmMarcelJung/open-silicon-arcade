# SPDX-License-Identifier: Apache-2.0
# flashwr: flash writer, runs from the octal PSRAM at 0x20000000 (fast_run.py), data/stack in SRAM1
MARCH = rv32emc_zicsr_zicntr_zifencei
MABI = ilp32e
RISCV_PREFIX ?= riscv-none-elf-
EFFORT = -O2
APP_SRC += main.c ../flash.c
APP_INC += -I . -I ..
USER_FLAGS += \
-Wl,--defsym,__neorv32_rom_size=64k \
-Wl,--defsym,__neorv32_rom_base=0x20000000 \
-Wl,--defsym,__neorv32_ram_size=12k \
-Wl,--defsym,__neorv32_ram_base=0x80000000
-include ../../local.mk
ifeq ($(NEORV32_HOME),)
$(error set NEORV32_HOME to the vendor/neorv32 directory of a DI-OWAS chip checkout, e.g. in platform/di-owas/local.mk)
endif
include $(NEORV32_HOME)/sw/common/common.mk
