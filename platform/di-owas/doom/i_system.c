// SPDX-License-Identifier: GPL-2.0-or-later
// SPDX-FileCopyrightText: 1993-1996 id Software, Inc.
// SPDX-FileCopyrightText: 2021 Sylvain Munaut
// SPDX-FileCopyrightText: 2026 Marcel Jung
// i_system.c - DI-OWAS system backend for the doom_riscv engine (based on doom_riscv/src/riscv/i_system.c)
#include <stdarg.h>
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include "doomdef.h"
#include "doomstat.h"
#include "d_main.h"
#include "d_net.h"
#include "g_game.h"
#include "m_misc.h"
#include "i_sound.h"
#include "i_video.h"
#include "i_system.h"

#include "owas_doom.h"
#include "i_input.h"

// Zone: what the heap has left, minus a reserve for newlib malloc (W_Init, stdio)
#define MALLOC_RESERVE (256U * 1024U)
#define ZONE_MAX       (16U * 1024U * 1024U)

extern char __heap_end[];
extern void *_sbrk(ptrdiff_t incr);


void I_Init(void)
{
#if DOOM_INPUT
    I_InputInit();
#endif
}

byte *I_ZoneBase(int *size)
{
    char *cur = _sbrk(0);
    ptrdiff_t avail = __heap_end - cur - (ptrdiff_t)MALLOC_RESERVE;
    if (avail <= 0)
        I_Error("I_ZoneBase: no PSRAM left");
    if (avail > (ptrdiff_t)ZONE_MAX)
        avail = ZONE_MAX;
    *size = (int)avail;
    printf("I_ZoneBase: %d KB at %p\n", *size / 1024, (void *)cur);
    return (byte *)_sbrk(avail);
}

// 35 Hz tics from the cycle counter
int I_GetTime(void)
{
    return (int)(cpu_cycles() / CYCLES_PER_TIC);
}

void I_StartFrame(void)
{
}

void I_StartTic(void)
{
#if DOOM_INPUT
    I_InputTic();
#endif
}

ticcmd_t *I_BaseTiccmd(void)
{
    static ticcmd_t emptycmd;
    return &emptycmd;
}

void I_Quit(void)
{
    D_QuitNetGame();
    I_ShutdownGraphics();
    printf("I_Quit\n");
    exit(0);
}

byte *I_AllocLow(int length)
{
#if DOOM_VGA
    // 64 B aligned: the DMA and the eFPGA VGA scan-out read the screens in 64 B bursts (never freed)
    byte *raw = (byte *)malloc((size_t)length + 63U);
    if (raw == NULL)
        I_Error("I_AllocLow: out of memory (%d bytes)", length);
    byte *mem = (byte *)(((uintptr_t)raw + 63U) & ~(uintptr_t)63U);
#else
    byte *mem = (byte *)malloc((size_t)length);
    if (mem == NULL)
        I_Error("I_AllocLow: out of memory (%d bytes)", length);
#endif
    memset(mem, 0, (size_t)length);
    return mem;
}

void I_Tactile(int on, int off, int total)
{
    (void)on; (void)off; (void)total;
}

void I_Error(char *error, ...)
{
    va_list ap;
    uint64_t now = cpu_cycles();
    va_start(ap, error);
    printf("I_Error: ");
    vprintf(error, ap);
    printf("\n");
    va_end(ap);
    printf("END gametic %d cycles %lu%09lu\n", gametic,
           (unsigned long)(now / 1000000000ULL), (unsigned long)(now % 1000000000ULL));
    if (demorecording)
        G_CheckDemoStatus();
    D_QuitNetGame();
    I_ShutdownGraphics();
    exit(1);
}

void trap_report(uint32_t cause, uint32_t epc, uint32_t tval)
{
    printf("\nTRAP mcause 0x%08lx mepc 0x%08lx mtval 0x%08lx\n",
           (unsigned long)cause, (unsigned long)epc, (unsigned long)tval);
    for (;;)
        ;
}
