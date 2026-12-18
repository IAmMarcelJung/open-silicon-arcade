// SPDX-License-Identifier: Apache-2.0
// menu_progress.h: while a game started by the game menu initialises (before it switches the VGA output to its own
// frame), it fills the menu's "STARTING" bar (second bar on the menu screen, gamemenu/menu/main.c bar row 10) to
// pct % (common/menu/menu_load.c). No-op when the game was not started by the menu.
#ifndef GAMEMENU_MENU_PROGRESS_H
#define GAMEMENU_MENU_PROGRESS_H
#include <stdint.h>
#include "resident.h"
#include "../../../common/menu/menu_colours.h"
#include "../../../common/menu/menu_load.h"

#define MENU_FB_W   320
#define MENU_BAR_X0 16
#define MENU_BAR_W  288     // 320 - 2 * 16
#define MENU_BAR_Y0 168     // text row 10: 4 + 16 * 10, + 4
#define MENU_BAR_H  8       // 1-px frame (menu/main.c bar_empty()) around the fill
#define MENU_BAR_C  MENU_RGB222(MENU_RGB_HI)   // RGB222 (identity palette), as the menu's bar

// loading animation: the dot ring of the DI-OWAS logo (tools/logo_ring.py) has its own palette entries, dot k core
// MENU_RING_CORE + k, edge MENU_RING_EDGE + k (outer ring k = 0..23, inner ring 24..39). The menu lights the outer
// ring while it copies the game from the flash, the game the inner ring while it starts.
#define MENU_RING_CORE   64
#define MENU_RING_EDGE   128
#define MENU_RING_OUTER  24
#define MENU_RING_INNER  16
#define MENU_RING_CORE_C MENU_RGB222(MENU_RGB_FG)       // white
#define MENU_RING_EDGE_C 0x2A                           // grey (logo artwork)
#define MENU_RING_LIT_C  MENU_RGB222(MENU_RGB_HI)       // gold
#define MENU_RING_LITE_C MENU_RGB222(MENU_RGB_HI_DIM)   // dark gold (edge)

// light ring dots [from, to) (to = from: none); lit = 0 sets them back to white
static inline void menu_ring(unsigned from, unsigned to, int lit)
{
    volatile uint8_t *pal = (volatile uint8_t *)MENU_PAL;
    for (unsigned k = from; k < to; k++) {
        pal[MENU_RING_CORE + k] = lit ? MENU_RING_LIT_C : MENU_RING_CORE_C;
        pal[MENU_RING_EDGE + k] = lit ? MENU_RING_LITE_C : MENU_RING_EDGE_C;
    }
}

// bar pixels for [from, to) percent (rows inside the frame)
static inline void menu_bar_fill(unsigned from, unsigned to)
{
    unsigned x0 = MENU_BAR_X0 + 1 + menu_cells(from, MENU_BAR_W - 2), x1 = MENU_BAR_X0 + 1 + menu_cells(to, MENU_BAR_W - 2);
    for (unsigned y = MENU_BAR_Y0 + 1; y < MENU_BAR_Y0 + MENU_BAR_H - 1; y++)
        for (unsigned x = x0; x < x1; x++)
            ((volatile uint8_t *)MENU_FB)[y * MENU_FB_W + x] = MENU_BAR_C;
}

// menu_load draw callbacks: the menu's flash copy (bar + outer ring), a game's start-up (bar + inner ring)
static inline void menu_fill_outer(unsigned from, unsigned to)
{
    menu_bar_fill(from, to);
    menu_ring(menu_cells(from, MENU_RING_OUTER), menu_cells(to, MENU_RING_OUTER), 1);
}

static inline void menu_fill_inner(unsigned from, unsigned to)
{
    menu_bar_fill(from, to);
    menu_ring(MENU_RING_OUTER + menu_cells(from, MENU_RING_INNER), MENU_RING_OUTER + menu_cells(to, MENU_RING_INNER), 1);
}

static inline void menu_fill_none(unsigned from, unsigned to)
{
    (void)from;
    (void)to;
}

// A game's start-up progress: no-op unless the menu started it.
static inline void menu_progress(unsigned pct)
{
    static menu_load_t load;
    if (*(volatile uint32_t *)RES_MAGIC != MENU_MAGIC)
        return;
    if (!load.draw)
        menu_load_init(&load, menu_fill_inner, 0, 0, 0);
    menu_load_to(&load, pct);
}
#endif
