// SPDX-License-Identifier: GPL-2.0-or-later
// SPDX-FileCopyrightText: 2021 Sylvain Munaut
// SPDX-FileCopyrightText: 2026 Marcel Jung
// i_main.c - DI-OWAS Doom entry point
#include <stdio.h>

#include "doomdef.h"
#include "d_main.h"
#include "m_argv.h"

#include "owas_doom.h"

extern const unsigned char wad_start[], wad_end[];
extern char __heap_start[], __heap_end[];

int main(void)
{
    static char *argv[] = { "doom", NULL };
    myargc = 1;
    myargv = argv;

    printf("\nDI-OWAS DOOM (F_CPU %lu Hz)\n", (unsigned long)F_CPU);
    printf("WAD %p, %lu bytes; heap %p..%p\n", (void *)wad_start, (unsigned long)(wad_end - wad_start),
           (void *)__heap_start, (void *)__heap_end);
#ifdef DOOM_TIMEDEMO
    printf("timedemo %s\n", DOOM_TIMEDEMO);
#endif
    D_DoomMain();
    return 0;
}
