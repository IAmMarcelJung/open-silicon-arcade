// SPDX-License-Identifier: GPL-2.0-or-later
// SPDX-FileCopyrightText: 2021 Sylvain Munaut
// SPDX-FileCopyrightText: 2026 Marcel Jung
/*
 * libc_backend.c — minimal newlib syscall backend for greyhound_v1 Doom port
 *
 * The newlib calls (heap, read-only files, stdout) are common/libc_rofs.c; here: the flash WAD, the console,
 * _exit and handle_syscall() (called from the CV32E40X ecall handler in start.S).
 */

#include <errno.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

#include <machine/syscall.h>
#include <newlib.h>

#include "greyhound_v1.h"
#include "fbcon.h"
#include "libc_rofs.h"

#undef errno
extern int errno;

/* ── Files: the WAD in boot flash (memory-mapped), served read-only by common/libc_rofs.c (also the heap) ── */
/* doom_riscv/src/riscv/d_main.c calls D_AddFile("doom1.wad") ("doom1.wad" => shareware).                  */
/* doom1-min.wad: doom1.wad with sound/music/MIDI lumps stripped (no-sound port), tools/strip_wad.py:       */
/*   3,393,181 bytes (doom1.wad 4,196,020; doomu.wad 12,408,292).                                          */
#define WAD_NAME         "doom1.wad"
#define WAD_MIN_LEN      3393181U
#define WAD_HDR_NUMLUMPS 1               /* WAD header words: magic, numlumps, infotableofs */
#define WAD_HDR_DIR_OFS  2
#define WAD_DIR_ENTRY    16u             /* directory entry bytes */

const void *flash_file_map(const char *path, size_t *len)
{
    if (strcmp(path, WAD_NAME) != 0)
        return NULL;
#ifdef WAD_LEN_FROM_HDR
    /* SOUND=1 WAD (doom1-snd.wad): length = directory end (header: numlumps, infotableofs) */
    const uint32_t *hdr = (const uint32_t *)(WAD_FLASH_ADDR);
    *len = hdr[WAD_HDR_DIR_OFS] + hdr[WAD_HDR_NUMLUMPS] * WAD_DIR_ENTRY;
#else
    *len = WAD_MIN_LEN;
#endif
    return (const void *)(WAD_FLASH_ADDR);
}

/* ── stdout: on-screen console (UART mirror; TX pad dead on the die we tested) ── */
void rofs_console_write(const char *p, size_t n)
{
    for (size_t i = 0; i < n; i++)
        fbcon_putc(p[i]);
}

void _exit(int status)
{
    (void)status;
    __asm__ volatile("wfi");
    while (1);
}

/* ── ecall dispatcher (called from handlers.S handle_ecall) ─────── */

long __syscall_error(long a0) { errno = (int)-a0; return -1; }

void unimplemented_syscall(void)
{
    fbcon_puts("UNIMPLEMENTED SYSCALL\n");
}

void handle_syscall(long a0, long a1, long a2, long a3,
                    long a4 __attribute__((unused)),
                    long a5 __attribute__((unused)),
                    long a6 __attribute__((unused)),
                    long a7)
{
    switch (a7) {
    case SYS_exit:  _exit((int)a0);                             break;
    case SYS_read:  _read((int)a0, (void *)a1, (size_t)a2);    break;
    case SYS_write: _write((int)a0, (void *)a1, (size_t)a2);   break;
    case SYS_open:  _open((const char *)a0, (int)a1, (int)a2); break;
    case SYS_close: _close((int)a0);                            break;
    case SYS_lseek: _lseek((int)a0, (off_t)a1, (int)a2);       break;
    case SYS_fstat: _fstat((int)a0, (struct stat *)a1);         break;
    case SYS_getpid: _getpid();                                  break;
    case SYS_kill:  _kill((int)a0, (int)a1);                    break;
    case SYS_brk:   _brk((void *)a0);                           break;
    default: unimplemented_syscall(); break;
    }
}
