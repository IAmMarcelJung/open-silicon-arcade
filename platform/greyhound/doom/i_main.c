// SPDX-License-Identifier: GPL-2.0-or-later
// SPDX-FileCopyrightText: 2021 Sylvain Munaut
// SPDX-FileCopyrightText: 2026 Marcel Jung
/*
 * i_main.c — greyhound_v1 entry point for the doom_riscv port.
 * Loads the framebuffer bitstream (CPU -> REG_BITSTREAM, designer flow), then
 * stdout goes to the on-screen console (UART TX pad is dead) and D_DoomMain runs.
 * WAD: doom_riscv/src/riscv/d_main.c opens "doom1.wad" via libc_backend.c's
 * flash filesystem at WAD_FLASH_ADDR.
 */

#include <stdio.h>

#include "doomdef.h"
#include "d_main.h"

#include "greyhound_v1.h"
#include "cpu.h"
#include "fb.h"
#include "fbcon.h"
#include "psram.h"
#if MENU
#include "menu.h"
#if MENU_EXT
#include "combo_games.h"
static const char *const menu_games[] = COMBO_GAMES;
#define MENU_SELF COMBO_DOOM
#else
static const char *const menu_games[] = {"DOOM"};
#define MENU_SELF 0
#endif
#define MENU_GAMES ((int)(sizeof menu_games / sizeof menu_games[0]))
#endif
#if LOADING_ANIM
#include "loading_pct.h"
#if LOADING_PROFILE
#include "frame_mark.h"
// rvsim -M: one FRAME_MARK strobe at the loading start and per console event; tools/loading_table.py -> loading_pct.h
void menu_loading_event(int idx)
{
    (void)idx;
    frame_strobe();
}
#endif
#endif
#ifdef FB_CFG_RETRY
#include "fab_cfg.h"
#define MS_PER_S          1000u
#define FB_CFG_HOLD_CYCLES ((uint32_t)((uint64_t)F_CPU * FB_CFG_HOLD_MS / MS_PER_S))
#endif

int main(void)
{
    psram_set_mode(DOOM_PSRAM_MODE);
    fb_init();
#if CFG_SKIP_SELFTEST
    bool kept = fab_cfg_kept();         // the previous image's picture stays up: no selftest, no clear
    if (!kept && !fb_selftest())
        cpu_sleep_forever();
    if (!kept)
        fb_clear(FB_BLACK);
#else
    bool kept = false;
    // Fabric config wait + SRAM read-back (~6 ms; config wait only with FB_READBACK=0, the
    // FB_VGA_MARK default, see fb.c); failure = wfi, which the bench sees as core_sleep.
    if (!fb_selftest())
        cpu_sleep_forever();
    fb_clear(FB_BLACK);
#endif
    fbcon_init();
#if MENU
#if MENU_EXT
    if (!kept)                          // the selector's menu is on the screen unless the fabric was reloaded
        menu_show(menu_games, MENU_GAMES, MENU_SELF);
#else
    (void)menu_run(menu_games, MENU_GAMES);    // one game for now
#endif
#if LOADING_ANIM
    menu_loading_start(menu_games[MENU_SELF], doom_loading_pct, DOOM_LOADING_EVENTS);
#else
    fb_clear(FB_BLACK);
    fbcon_goto(0, 0);
#endif
#endif

    fbcon_colour(FB_CYAN, FB_BLACK);
    printf("GREYHOUND DOOM\n");
    fbcon_colour(FB_WHITE, FB_BLACK);
    printf("WAD AT 0x%08lx\n", (unsigned long)(WAD_FLASH_ADDR));
#ifdef FB_CFG_RETRY
    fab_cfg_report();                   // boot debug: per-load outcome, held for the camera
    cpu_spin_cycles(FB_CFG_HOLD_CYCLES);
#endif

    D_DoomMain();

    /* D_DoomMain never returns. */
    while (1)
        __asm__ volatile("wfi");

    return 0;
}
