// SPDX-License-Identifier: Apache-2.0
// doom_platform.h - DI-OWAS platform settings for the engine (force-included via -include)
#pragma once
// Hot renderer globals in on-chip SRAM (doom.ld .sram0_bss / .sram1_bss, zeroed by start.S); the engine marks
// them with the placement hooks of doomtype.h. SRAM_DATA: 2 = scalars + clip arrays (hot functions kept out of
// line), 3 = + the larger tables.
#if defined(SRAM_DATA) && SRAM_DATA >= 2
#define SRAM_HOT      __attribute__((section(".sram0_bss")))
#define SRAM_HOT1     __attribute__((section(".sram1_bss")))
#define SRAM_NOINLINE __attribute__((noinline))
#endif
#if defined(SRAM_DATA) && SRAM_DATA >= 3
#define SRAM_HOT3     __attribute__((section(".sram0_bss")))
#endif
// hot scratch data in on-chip SRAM1 (doom.ld .sram1_bss)
#define FAST_BSS __attribute__((section(".sram1_bss")))
// boot-flash WAD address: only used by the engine's WAD_XIP / WAD_FAB options (off on DI-OWAS)
#define WAD_FLASH_ADDR 0
// start-up progress for the game menu bar (boot_progress.c), engine hook of riscv/d_main.c
#ifndef __ASSEMBLER__
void boot_stage(int k);
#endif
#define BOOT_STAGE(k) boot_stage(k)
// engine m_menu.c NO_SAVELOAD (Makefile SAVELOAD=0): the message instead of Load / Save Game
#define NO_SAVELOAD_MSG "LOAD / SAVE IS NOT AVAILABLE\nON DI-OWAS.\n\nPRESS A OR ENTER."
