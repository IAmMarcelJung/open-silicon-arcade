// SPDX-License-Identifier: GPL-2.0-or-later
// SPDX-FileCopyrightText: 2021 Sylvain Munaut
// SPDX-FileCopyrightText: 2026 Marcel Jung
// libc_backend.c — newlib system calls for Wolf3D on greyhound_v1.
//
// Files: the read-only data pack (tools/mkpak.py, common/wolf3d/wpak.h) in flash at DATA_FLASH_ADDR, served by the
// shared common/libc_rofs.c (also the heap); VSWAP is mapped in place (flash_file_map, id_pm_flash.cpp). stdout /
// stderr go to the framebuffer console. Here: exit, and start.S's ecall path (handle_syscall: newlib entry points
// that bypassed the functions).

#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

#include <machine/syscall.h>

#include "greyhound_v1.h"
#include "fbcon.h"
#include "libc_rofs.h"
#include "wolf3d/wpak.h"
#include "wolf3d/wolf_loading.h"
#if MENU_EXT
#include "cpu.h"
#include "fab_cfg.h"
#include "menu.h"
#endif
// The read-only data pack in flash; common/libc_rofs.c does the file, console and heap calls.
const void *flash_file_map(const char *path, size_t *len)
{
    return wpak_map((const void *)DATA_FLASH_ADDR, path, len);
}

void rofs_console_write(const char *p, size_t n)
{
    for (const char *end = p + n; p < end; p++)
        fbcon_putc(*p);
}

void rofs_event(void)
{
    wolf_loading_event();
}

// ── Exit ──
#if MENU_EXT
#define MSTATUS_MIE_BIT   (1u << 3)
#define RESET_VECTOR_OFS  0x80u        // cv32e40x __boot_address of the image at flash 0: the boot selector
#define EXIT_ERROR_HOLD_MS 5000u       // Quit("error"): its text (puts, on screen + UART) stays up this long first
#define EXIT_MS_PER_S     1000u
void snd_quiesce(void);
__attribute__((weak)) void snd_quiesce(void) {}
#endif

// MENU_EXT: every exit (menu Quit = status 0, Quit("error") = 1) restarts through the boot selector, whose menu
// waits for a press; the fabric stays configured (CFG_SKIP_SAME handoff). Traps never get here (their screen stays).
void _exit(int status)
{
    (void)status;
#if MENU_EXT
    if (status) {
#if FB_PAL_EN || FB_PAL_TAG
        fb_palette_console();
#endif
        cpu_spin_cycles(F_CPU / EXIT_MS_PER_S * EXIT_ERROR_HOLD_MS);
    }
    __asm__ volatile("csrc mstatus, %0" ::"r"(MSTATUS_MIE_BIT));
    __asm__ volatile("csrw mie, zero");
    snd_quiesce();
    menu_mark_return();
    fab_cfg_handoff_write();
    ((void (*)(void))(FLASH_BASE + RESET_VECTOR_OFS))();
#endif
#if FB_PAL_EN || FB_PAL_TAG
    fb_palette_console();   // Quit text readable
#endif
    for (;;)
        __asm__ volatile("wfi");
}

// ── ecall path (start.S): a newlib call that bypassed the functions above ──
void unimplemented_syscall(void)
{
#if FB_PAL_EN || FB_PAL_TAG
    fb_palette_console();
#endif
    fbcon_puts("UNIMPLEMENTED SYSCALL\n");
}

long handle_syscall(long a0, long a1, long a2, long a3, long a4, long a5, long a6, long nr)
{
    (void)a3;
    (void)a4;
    (void)a5;
    (void)a6;
    switch (nr) {
    case SYS_read:   return _read((int)a0, (void *)a1, (size_t)a2);
    case SYS_write:  return _write((int)a0, (const void *)a1, (size_t)a2);
    case SYS_open:   return _open((const char *)a0, (int)a1, (int)a2);
    case SYS_close:  return _close((int)a0);
    case SYS_lseek:  return _lseek((int)a0, (off_t)a1, (int)a2);
    case SYS_fstat:  return _fstat((int)a0, (struct stat *)a1);
    case SYS_getpid: return _getpid();
    case SYS_kill:   return _kill((int)a0, (int)a1);
    case SYS_brk:    return _brk((void *)a0);
    case SYS_exit:   _exit((int)a0);
    default:
        unimplemented_syscall();
        errno = ENOSYS;
        return -1;
    }
}
