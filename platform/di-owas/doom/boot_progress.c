// SPDX-License-Identifier: Apache-2.0
// boot_progress.c - DI-OWAS Doom start-up progress: the engine's BOOT_STAGE(k) hook (doom_platform.h) fills the
// game menu's "STARTING" bar (gamemenu/menu_progress.h; no-op when not started by the menu). Percent at the end of
// each stage from owsim BOOT_PROFILE runs. R_Init (between stages 5 and 6) prints progress dots and one line per
// sub-step: ../owas.c calls boot_console_line() for each, which advances the bar (boot_rinit_pct).
// BOOT_PROFILE=1 build: prints "STAGE k mcycle" per stage and "EV i mcycle" per R_Init event.
#include <stdint.h>
#include <stdio.h>
#include "../gamemenu/menu_progress.h"

#define STAGE_RINIT_START 5
#define STAGE_RINIT_DONE  6
static const unsigned char boot_pct[13] = {0, 4, 4, 4, 6, 6, 75, 88, 88, 89, 93, 100, 100};
static const unsigned char boot_rinit_pct[21] = {13, 21, 48, 48, 48, 52, 57, 60, 64, 67, 69, 72, 72, 73, 73, 73, 73, 73, 74, 74, 74};
static menu_load_t rinit;               // R_Init events -> boot_rinit_pct (common/menu/menu_load.c)
static int rinit_on;
#ifdef BOOT_PROFILE
#define PROFILE_EVENTS 64
static uint32_t boot_ev_cyc[PROFILE_EVENTS];
static uint32_t mcycle(void) { uint32_t lo; __asm__ volatile ("csrr %0, mcycle" : "=r"(lo)); return lo; }

static void rinit_mark(int idx)
{
    if (idx < PROFILE_EVENTS)
        boot_ev_cyc[idx] = mcycle();
}
#else
#define rinit_mark 0
#endif

static void rinit_draw(unsigned from, unsigned to)
{
    (void)from;
    menu_progress(to);
}

void boot_console_line(void)
{
    if (rinit_on)
        menu_load_event(&rinit);
}

void boot_stage(int k)
{
    if (k == STAGE_RINIT_DONE) {
#ifdef BOOT_PROFILE
        for (int i = 0; i <= rinit.idx && i < PROFILE_EVENTS; i++)
            printf("EV %d %lu\n", i, (unsigned long)boot_ev_cyc[i]);
#endif
        rinit_on = 0;
    }
#ifdef BOOT_PROFILE
    printf("STAGE %d %lu\n", k, (unsigned long)mcycle());
#endif
    menu_progress(boot_pct[k]);
    if (k == STAGE_RINIT_START) {
        menu_load_init(&rinit, rinit_draw, rinit_mark, boot_rinit_pct, sizeof boot_rinit_pct);
        rinit_on = 1;
    }
}
