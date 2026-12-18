// SPDX-License-Identifier: GPL-2.0-or-later
// SPDX-FileCopyrightText: 1993-1996 id Software, Inc.
// SPDX-FileCopyrightText: 2021 Sylvain Munaut
// SPDX-FileCopyrightText: 2026 Marcel Jung
/*
 * i_system.c — FazyRV ExoTiny system backend for the doom_riscv port.
 * Time (EXO_TIME): tic = one tic per frame (singletics, deterministic: no timer on ExoTiny without the
 * fabric), rdcycle = 35 Hz from rdcycle (rvsim only: CONF MIN has no CSRs; for comparisons with v1),
 * fabric = 35 Hz tic counter in the m4 fabric on GPI.
 */

#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "doomdef.h"
#include "doomstat.h"
#include "d_main.h"
#include "g_game.h"
#include "m_misc.h"
#include "i_sound.h"
#include "i_video.h"
#include "i_system.h"

#include "exotiny.h"

void I_Init(void)
{
}

/* Zone = what _sbrk has left after .bss and the screens, minus a reserve for newlib malloc. */
#define MALLOC_RESERVE (64U * 1024U)
#define KIB 1024

extern char __heap_end[];
extern void *_sbrk(ptrdiff_t incr);

byte *I_ZoneBase(int *size)
{
    char *cur = _sbrk(0);
    ptrdiff_t avail = __heap_end - cur - (ptrdiff_t)MALLOC_RESERVE;
    if (avail <= 0)
        I_Error("I_ZoneBase: no RAM left");
    *size = (int)avail;
    printf("ZONE %d KB\n", *size / KIB);
    return (byte *)_sbrk(avail);
}

#if EXO_TIME == EXO_TIME_TIC
/* Every call is one tic later: wipes and waits advance, the game itself runs singletics. */
int I_GetTime(void)
{
    static int tics;
    return ++tics;
}
#elif EXO_TIME == EXO_TIME_FABRIC
/* Unwraps the 6-bit fabric counter: calls must come less than 64 tics (1.8 s) apart. */
int I_GetTime(void)
{
    static uint32_t prev;
    static int tics;
    uint32_t now = REG_GPI & GPI_TIC_MASK;
    tics += (int)((now - prev) & GPI_TIC_MASK);
    prev = now;
    return tics;
}
#else
#define CYCLES_PER_TIC (F_CPU / DOOM_TIC_RATE)
int I_GetTime(void)
{
    static uint32_t prev_cycles;
    static int overflow_tics;
    uint32_t now;
    __asm__ volatile("rdcycle %0" : "=r"(now));
    if (now < prev_cycles)
        overflow_tics += (int)(0x100000000ULL / CYCLES_PER_TIC);
    prev_cycles = now;
    return overflow_tics + (int)(now / (uint32_t)CYCLES_PER_TIC);
}
#endif

ticcmd_t *I_BaseTiccmd(void)
{
    static ticcmd_t emptycmd;
    return &emptycmd;
}

void I_StartFrame(void)
{
}

void I_StartTic(void)
{
    /* No input yet (GPI buttons later): Doom runs its demo loop. */
}

byte *I_AllocLow(int length)
{
    byte *mem = (byte *)_sbrk(length);
    if (mem == (byte *)-1)
        I_Error("I_AllocLow: out of memory (%d bytes)", length);
    memset(mem, 0, (size_t)length);
    return mem;
}

void I_Tactile(int on, int off, int total)
{
    (void)on; (void)off; (void)total;
}

static void hang(void)
{
    for (;;)
        __asm__ volatile("");
}

void I_Error(char *error, ...)
{
    va_list ap;
    va_start(ap, error);
    fprintf(stderr, "I_Error: ");
    vfprintf(stderr, error, ap);
    fprintf(stderr, "\n");
    va_end(ap);
    fflush(stderr);
    hang();
}

void I_Quit(void)
{
    hang();
}
