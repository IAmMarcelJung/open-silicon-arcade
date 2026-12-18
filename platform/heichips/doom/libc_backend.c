// SPDX-License-Identifier: GPL-2.0-or-later
// SPDX-FileCopyrightText: 2021 Sylvain Munaut
// SPDX-FileCopyrightText: 2026 Marcel Jung
/*
 * libc_backend.c — minimal newlib syscall backend, FazyRV ExoTiny Doom port
 *
 * The newlib calls (heap, read-only files, stdout) are common/libc_rofs.c; here: the flash WAD, stdout to the
 * sim char-out register, _exit.
 */

#include <errno.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

#include <machine/syscall.h>
#include <newlib.h>

#include "exotiny.h"
#include "libc_rofs.h"

#undef errno
extern int errno;

/* ── Files: the WAD in boot flash (memory-mapped), served read-only by common/libc_rofs.c (also the heap) ── */
/* d_main.c selects the IWAD by name ("doom1.wad" => shareware); doom1-min.wad (sound lumps stripped,        */
/* tools/strip_wad.py) = 3,393,181 bytes.                                                                    */
#define WAD_NAME    "doom1.wad"
#define WAD_MIN_LEN 3393181U

const void *flash_file_map(const char *path, size_t *len)
{
    if (strcmp(path, WAD_NAME) != 0)
        return NULL;
    *len = WAD_MIN_LEN;
    return (const void *)(FLASH_BASE + WAD_FLASH_OFFSET);
}

/* ── stdout: REG_SIMCHAR (ignored by the RTL, printed by rvsim -xm and the testbench); BOARD_CONSOLE = the
 * board's own rofs_console_write (gf180: debug SPI) ── */
#ifndef BOARD_CONSOLE
void rofs_console_write(const char *p, size_t n)
{
    for (size_t i = 0; i < n; i++)
        REG_SIMCHAR = (uint32_t)(unsigned char)p[i];
}
#endif

void _exit(int status)
{
    (void)status;
    for (;;)
        __asm__ volatile("");
}

