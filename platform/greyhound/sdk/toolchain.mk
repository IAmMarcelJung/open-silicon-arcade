# toolchain.mk — shared RISC-V toolchain settings for greyhound firmware.
#
# Defaults to the riscv-none-elf- cross toolchain on PATH (xpack), which is what
# is actually installed here and what the Doom port builds with.  Override on the
# command line for a different install, e.g. an SDK under $(RISCV):
#   make RISCV_EXE_PREFIX=/opt/riscv/bin/riscv32-unknown-elf-
#
# CV_SW_TOOLCHAIN / RISCV are kept only so that override form keeps working; they
# are unused with the default prefix.
CV_SW_TOOLCHAIN  ?= /opt/riscv
RISCV            ?= $(CV_SW_TOOLCHAIN)
RISCV_EXE_PREFIX ?= riscv-none-elf-
RISCV_CC         ?= gcc
RISCV_GCC         = $(RISCV_EXE_PREFIX)$(RISCV_CC)
RISCV_AR          = $(RISCV_EXE_PREFIX)ar
RISCV_MARCH      ?= rv32ima_zicsr
