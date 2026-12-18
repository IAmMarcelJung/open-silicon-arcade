// SPDX-License-Identifier: Apache-2.0
// menu_return.h: return from a game to the resident game menu (gamemenu/resident.h). Does nothing when the game was
// not started by the menu (no "MENU" magic in the PSRAM, e.g. loaded with fast_run.py).
#ifndef GAMEMENU_MENU_RETURN_H
#define GAMEMENU_MENU_RETURN_H
#include <stdint.h>
#include "resident.h"

static inline void owas_exit_to_menu(void)
{
    if (*(volatile uint32_t *)RES_MAGIC != MENU_MAGIC)
        return;
    __asm__ volatile ("csrci mstatus, 8");   // interrupts off; the menu re-initialises everything it uses
    ((void (*)(void))RES_BASE)();
}
#endif
