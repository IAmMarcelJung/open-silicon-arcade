# doom.mk — Doom build for the ExoTiny-map RV32I boards (HeiChips ExoTiny, gf180 lean SoC), included by
# platform/heichips/doom/Makefile (HC empty) and platform/gf180/doom/Makefile (HC = this directory + /).
# The board Makefile may set: VIDEO_SRC, LCD_SRC (board video + LCD), BOARD_INC, BOARD_DEFS, CFG_EXTRA (stamp
# suffix of its build knobs), EMU_MAP (rvsim map option), TEXT_LAYOUT + LAYOUT_GEOM (I$ code layout, below),
# MARCH + FIXEDMUL_EXTERN (ISA; rv32i_zmmul: engine FixedMul = mul/mulh), CODE_LIMIT (code end check, below),
# VIDEO_SCALE (i_video.c: 1 = 160x120, 2 = each pixel + row twice), VIDEO_FULL (1: 120 shown rows, 0: 100),
# VIDEO_BAR_FULL (1: status bar at 320x32, each pixel once; needs VIDEO_SCALE 2).
HC        ?=
VIDEO_SRC ?= $(HC)i_video.c
LCD_SRC   ?= $(HC)lcd.c
BOARD_INC ?=
BOARD_DEFS ?=
CFG_EXTRA ?=
EMU_MAP   ?= -xm
VIDEO_SCALE ?= 1
VIDEO_FULL  ?= 1
VIDEO_BAR_FULL ?= 0
VIDEO_DEFS := -DVIDEO_SCALE=$(VIDEO_SCALE) -DVIDEO_BAR_FULL=$(VIDEO_BAR_FULL) \
    $(if $(filter 1,$(VIDEO_FULL)),-DVIDEO_FULLSCREEN)
MK_DEPS   := $(filter-out %.d,$(MAKEFILE_LIST))
CROSS   ?= riscv-none-elf-
CC       = $(CROSS)gcc
OBJCOPY  = $(CROSS)objcopy
OBJDUMP  = $(CROSS)objdump
READELF  = $(CROSS)readelf
NM       = $(CROSS)nm
SIZE     = $(CROSS)size
RVSIM   ?= $(HC)../rvsim/rvsim
PROFILE_PY ?= $(HC)../rvsim/profile.py

GAMES    := $(abspath ../../..)
DOOM_SRC := $(GAMES)/engines/doom_riscv/src
F_CPU    ?= 25000000
EXO_TIME ?= 0
EXO_CCX  ?= 0
MARCH    ?= rv32i
FIXEDMUL_EXTERN ?= 1
OPT      ?= -O2
EXTRA_CFLAGS ?=
WAD_SRC  ?= $(HC)doom1.wad
WAD_FILE := doom1-min.wad
WAD_FLASH_OFFSET := 393216
FLASH_BYTES := 16777216

LIB_DIRS := $(foreach l,libgcc.a libc_nano.a,-L$(dir $(shell $(CC) -march=rv32i -mabi=ilp32 -print-file-name=$(l))))
ARCH_FLAGS := -march=$(MARCH)_zicsr -mabi=ilp32 $(LIB_DIRS)

CFLAGS := $(ARCH_FLAGS) -std=gnu17 -Wall -Wno-incompatible-pointer-types $(OPT) -ffreestanding -fno-pic \
    -fomit-frame-pointer -nostartfiles -flto -ffunction-sections -fdata-sections --specs=nano.specs \
    -DNORMALUNIX -DF_CPU=$(F_CPU)UL -DFIXEDMUL_EXTERN=$(FIXEDMUL_EXTERN) -DROW_TABLES=1 -DCOL_UNROLL_PERIOD=1 -DEXO_TIME=$(EXO_TIME) -DEXO_CCX=$(EXO_CCX) -include $(HC)ccx.h $(VIDEO_DEFS) -DWAD_XIP=0 -DFRAME_LOG=0 \
    -DFRAME_MARK=0 -I. $(BOARD_INC) -I$(DOOM_SRC) -I$(GAMES)/common $(BOARD_DEFS) $(EXTRA_CFLAGS)
LDFLAGS := $(ARCH_FLAGS) -ffreestanding -nostartfiles -flto -Wl,-L,gen -Wl,-T,$(HC)exotiny.ld -Wl,-Map,gen/doom.map \
    -Wl,--gc-sections -Wl,--no-warn-rwx-segments -Wl,--strip-debug

# Code layout: TEXT_LAYOUT = linker lines placing hot functions at I-cache residues (common/tools/layout_text.py;
# gf180: text_layout.ld), copied to gen/text_layout_gen.ld for exotiny.ld. /dev/null =
# link order (HeiChips: ExoTiny has no I-cache).
TEXT_LAYOUT ?= /dev/null
GEN_LAYOUT_LD := gen/text_layout_gen.ld

include $(DOOM_SRC)/sources.mk
# r_rows.c (ROW_TABLES) is not in sources.mk; these engine files link last, as the former engine/ overlay (LTO order).
ENGINE_LATE := $(addprefix $(DOOM_SRC)/,m_fixed.c r_draw.c r_plane.c r_rows.c w_wad.c)
SOURCES_doom := $(filter-out d_main.c s_sound.c $(notdir $(ENGINE_LATE)),$(SOURCES_doom))
GEN_D_MAIN := gen/d_main_shareware.c
SRCS := $(addprefix $(DOOM_SRC)/,$(SOURCES_doom)) $(ENGINE_LATE) $(GEN_D_MAIN) \
    $(DOOM_SRC)/riscv/i_net.c $(DOOM_SRC)/riscv/s_sound.c \
    $(HC)start.S $(HC)i_main.c $(HC)i_system.c $(VIDEO_SRC) $(GAMES)/common/doom/i_sound_stub.c $(HC)libc_backend.c \
    $(GAMES)/common/libc_rofs.c $(LCD_SRC)   # no sound: shared stubs

.PHONY: all clean emu profile text-layout text-check elf-check FORCE
all: doom-full.bin

$(GEN_D_MAIN): $(DOOM_SRC)/riscv/d_main.c $(HC)tools/shareware_d_main.py
	mkdir -p gen
	python3 $(HC)tools/shareware_d_main.py $< $@

# build flags as a dependency: changing EXO_CCX / EXO_TIME / F_CPU / OPT / MARCH / FIXEDMUL_EXTERN / VIDEO_* rebuilds
CFG_STAMP := gen/cfg_$(EXO_CCX)_$(EXO_TIME)_$(F_CPU)_$(subst -,,$(OPT))_$(MARCH)_$(FIXEDMUL_EXTERN)_v$(VIDEO_SCALE)$(VIDEO_FULL)$(VIDEO_BAR_FULL)$(CFG_EXTRA).stamp
$(CFG_STAMP):
	mkdir -p gen
	rm -f gen/cfg_*.stamp
	touch $@

# soft_math.c overrides libgcc __mulsi3/__muldi3: no LTO (the references appear only at LTO codegen).
gen/soft_math.o: $(HC)soft_math.c $(HC)soft_math.h $(HC)ccx.h $(MK_DEPS) $(CFG_STAMP)
	mkdir -p gen
	$(CC) $(filter-out -flto,$(CFLAGS)) -fno-lto -c -o $@ $<

$(GEN_LAYOUT_LD): FORCE
	@mkdir -p gen
	@cmp -s $(TEXT_LAYOUT) $@ 2>/dev/null || cp $(TEXT_LAYOUT) $@

# Checks on the linked image (libgcc included): no divide insns (these cores have at most Zmmul; the gf180 nb
# core decodes div/rem as logic ops, no trap) and, with CODE_LIMIT set, every function ends at or below it (gf180:
# the I-cache covers the first 256 KB of code).
DIV_INSNS := div|divu|rem|remu
CODE_LIMIT ?=
ELF_CHECK = n=$$($(OBJDUMP) -d doom.elf | grep -cE '\s($(DIV_INSNS))\s'); \
    test $$n -eq 0 || { echo "doom.elf: $$n div/rem insns ($(MARCH) core has no divide)"; exit 1; }; \
    test -z "$(CODE_LIMIT)" || { e=$$($(READELF) -sW doom.elf | awk '$$4 == "FUNC" { print $$2, $$3 }' | \
      { m=0; while read a s; do e=$$((0x$$a + s)); [ $$e -le $$m ] || m=$$e; done; echo $$m; }); \
      test $$e -le $$(($(CODE_LIMIT))) || { printf 'doom.elf: code ends at 0x%X > CODE_LIMIT $(CODE_LIMIT)\n' $$e; exit 1; }; }

doom.elf: $(SRCS) gen/soft_math.o $(HC)exotiny.ld $(GEN_LAYOUT_LD) $(wildcard *.h $(HC)*.h) $(MK_DEPS) $(CFG_STAMP)
	mkdir -p gen
	$(CC) $(CFLAGS) $(LDFLAGS) -o $@ $(SRCS) gen/soft_math.o -lm
	$(SIZE) $@
	@($(ELF_CHECK)) || { rm -f $@; exit 1; }

elf-check: doom.elf
	@$(ELF_CHECK)

doom.bin: doom.elf
	$(OBJCOPY) -O binary $< $@
	@test $$(stat -c %s $@) -le $(WAD_FLASH_OFFSET) || { echo "doom.bin overlaps the WAD"; exit 1; }

# doom1.wad minus sound/music/MIDI lumps (no-sound port)
$(WAD_FILE): $(WAD_SRC) $(GAMES)/tools/strip_wad.py
	python3 $(GAMES)/tools/strip_wad.py $(WAD_SRC) $@

doom-full.bin: doom.bin $(WAD_FILE)
	cp doom.bin $@.tmp
	truncate -s $(WAD_FLASH_OFFSET) $@.tmp
	cat $(WAD_FILE) >> $@.tmp
	@test $$(stat -c %s $@.tmp) -le $(FLASH_BYTES) || { echo "image exceeds the 16 MB flash"; exit 1; }
	mv $@.tmp $@

# ── rvsim (EMU_MAP: -xm = ExoTiny map + timing, -xg = + gf180 periph) ─────────
EMU_MS   ?= 1200000
EMU_FRAME_MS ?= 20000
PROF_START_MS ?= 300000
PROF_END_MS   ?= $(EMU_MS)
EMU_OPTS ?=
MARK = 0x$(shell $(NM) doom.elf | awk '$$3 == "I_FinishUpdate" {print $$1}')
CALL_SYMS := __mulsi3 __muldi3 __udivsi3 __umodsi3 __divsi3 __modsi3 __divdi3 __udivdi3 __moddi3 __umoddi3 \
    R_DrawColumnLow R_DrawSpanLow R_MapPlane R_PointToAngle

HOST_CC ?= cc
$(RVSIM): $(RVSIM).c
	$(HOST_CC) -O2 -Wall -Wextra -o $@ $<

emu/calls.txt: doom.elf
	mkdir -p emu
	$(NM) doom.elf | awk 'BEGIN{split("$(CALL_SYMS)",a," "); for(i in a) w[a[i]]=1} ($$3 in w) {print $$1, $$3}' > $@

emu: doom-full.bin $(RVSIM)
	mkdir -p emu
	find emu -name 'frame_*.ppm' -delete
	$(RVSIM) $(EMU_MAP) $(EMU_OPTS) -t $(EMU_MS) -F emu -p $(EMU_FRAME_MS) -m $(MARK) doom-full.bin \
	  > emu/console.txt; test $$? -le 1
	ffmpeg -loglevel error -y -i emu/final.ppm emu/final.png

profile: doom-full.bin $(RVSIM) emu/calls.txt
	$(RVSIM) $(EMU_MAP) $(EMU_OPTS) -q -t $(PROF_END_MS) -S $(PROF_START_MS) -m $(MARK) -C emu/calls.txt \
	  -P emu/prof_raw.txt doom-full.bin 2> emu/profile_rvsim.txt; test $$? -le 1
	grep -E 'insns,|marker|calls|ExoTiny' emu/profile_rvsim.txt
	python3 $(PROFILE_PY) emu/prof_raw.txt doom.elf --nm $(NM) --top 25 --json emu/profile.json \
	  | tee emu/profile.txt

# Profile-guided code layout (common/tools/layout_text.py with this board's LAYOUT_GEOM): run
# traces of a link-order build (the first window trains, the others are held out), hot functions placed at
# I-cache residues -> TEXT_LAYOUT, rebuild, check. Frames stay identical (placement only).
LAYOUT_TOOLS := $(GAMES)/common/tools
LAYOUT_PY    := python3 $(LAYOUT_TOOLS)/layout_text.py
LAYOUT_SO    := gen/layout_eval.so
LAYOUT_DIR   := gen/text-layout
LAYOUT_GEOM  ?=
LAYOUT_STEP  ?= 4
LAYOUT_HOT   ?= 0.05
LAYOUT_OUT   ?= $(TEXT_LAYOUT)
TRACE_STARTS ?= 300000 450000 600000
TRACE_MS     ?= 20000
LAYOUT_TRACES = $(foreach s,$(TRACE_STARTS),$(LAYOUT_DIR)/trace_$(s).bin)

$(LAYOUT_SO): $(LAYOUT_TOOLS)/layout_eval.c
	@mkdir -p $(dir $@)
	$(HOST_CC) -O2 -Wall -Wextra -shared -fPIC -o $@ $<

text-layout: $(LAYOUT_SO) $(RVSIM)
	$(MAKE) doom-full.bin TEXT_LAYOUT=/dev/null
	mkdir -p $(LAYOUT_DIR)
	cp gen/doom.map $(LAYOUT_DIR)/doom.map
	for s in $(TRACE_STARTS); do \
	  e=$$((s + $(TRACE_MS))); \
	  $(RVSIM) $(EMU_MAP) $(EMU_OPTS) -q -t $$e -S $$s -E $$e -R $(LAYOUT_DIR)/trace_$$s.bin doom-full.bin \
	    > /dev/null 2>&1 & \
	done; wait
	$(LAYOUT_PY) opt --map $(LAYOUT_DIR)/doom.map --lib $(LAYOUT_SO) --trace $(firstword $(LAYOUT_TRACES)) \
	  --valid $(wordlist 2,99,$(LAYOUT_TRACES)) $(LAYOUT_GEOM) --res-step $(LAYOUT_STEP) \
	  --hot-pct $(LAYOUT_HOT) -o $(LAYOUT_OUT)
	$(MAKE) doom-full.bin text-check

# Every hot function landed at its residue.
text-check: doom.elf
	$(LAYOUT_PY) check --map gen/doom.map --ld $(GEN_LAYOUT_LD) $(LAYOUT_GEOM)

clean:
	rm -f doom.elf doom.bin doom-full.bin $(WAD_FILE)
	rm -rf gen emu
