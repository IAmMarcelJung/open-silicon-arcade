// SPDX-License-Identifier: GPL-2.0-or-later
// SPDX-FileCopyrightText: 2021 Sylvain Munaut
// SPDX-FileCopyrightText: 2026 Marcel Jung
/*
 * i_main.c — FazyRV ExoTiny entry point for the doom_riscv port.
 * WAD: doom_riscv/src/riscv/d_main.c opens "doom1.wad" via libc_backend.c's
 * flash filesystem at FLASH_BASE + WAD_FLASH_OFFSET.
 */

#include <stdio.h>

#include "doomdef.h"
#include "d_main.h"

#include "exotiny.h"
#include <lcd.h>   /* <>: the board directory (-I.) first, also for gf180 */
#include "soft_math.h"
#include "r_rows.h"

#ifndef BOARD_NAME
#define BOARD_NAME "EXOTINY"
#endif

extern boolean singletics;

int main(void)
{
    soft_math_init();
    R_InitRowTables();
    lcd_init();
    printf(BOARD_NAME " DOOM\n");
#if EXO_TIME == EXO_TIME_TIC
    singletics = true;
#endif
    D_DoomMain();
    for (;;)
        __asm__ volatile("");
    return 0;
}
