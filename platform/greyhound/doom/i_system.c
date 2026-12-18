// SPDX-License-Identifier: GPL-2.0-or-later
// SPDX-FileCopyrightText: 1993-1996 id Software, Inc.
// SPDX-FileCopyrightText: 2021 Sylvain Munaut
// SPDX-FileCopyrightText: 2026 Marcel Jung
/*
 * i_system.c — greyhound_v1 system backend for doom_riscv port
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

#include "greyhound_v1.h"
#include "cpu.h"
#include "fb.h"
#include "fbcon.h"
#if PAD
#include "i_pad.h"
#if MENU
#include "menu.h"
#endif
#if CFG_SKIP_SAME
#include "fab_cfg.h"
#endif
#endif

/* ── I_Init ──────────────────────────────────────────────────────── */

void I_Init(void)
{
#if PAD
    I_PadInit();
#endif
}

/* ── I_ZoneBase ──────────────────────────────────────────────────── */
/* Zone = what _sbrk has left after .bss and the screens (V_Init runs */
/* first), minus a reserve for newlib malloc (W_Init, stdio, alloca.h). */

#ifndef MALLOC_RESERVE_KB
#define MALLOC_RESERVE_KB 64U        /* W_Init takes ~40 B per WAD lump from it (Makefile MALLOC_RESERVE_KB) */
#endif
#define MALLOC_RESERVE (MALLOC_RESERVE_KB * 1024U)
#define KIB 1024

extern char __heap_end[];
extern void *_sbrk(ptrdiff_t incr);

byte *I_ZoneBase(int *size)
{
    char *cur = _sbrk(0);
    ptrdiff_t avail = __heap_end - cur - (ptrdiff_t)MALLOC_RESERVE;
    if (avail <= 0)
        I_Error("I_ZoneBase: no PSRAM left");
    *size = (int)avail;
    printf("ZONE %d KB\n", *size / KIB);
    return (byte *)_sbrk(avail);
}

/* ── I_GetTime ───────────────────────────────────────────────────── */
/*
 * Returns 35 Hz tics derived from the rdcycle CSR.
 * Handles the 32-bit cycle counter wrap-around (~85.9 s at 50 MHz).
 */
int I_GetTime(void)
{
    static uint32_t prev_cycles = 0;
    static int      overflow_tics = 0;

    uint32_t now;
    __asm__ volatile("rdcycle %0" : "=r"(now));

    if (now < prev_cycles) {
        /* 32-bit wrap: add the tics equivalent to the full 32-bit range */
        overflow_tics += (int)(0x100000000ULL / CYCLES_PER_TIC);
    }
    prev_cycles = now;

    return overflow_tics + (int)(now / (uint32_t)CYCLES_PER_TIC);
}

/* ── I_BaseTiccmd ────────────────────────────────────────────────── */

ticcmd_t *I_BaseTiccmd(void)
{
    static ticcmd_t emptycmd;
    return &emptycmd;
}

/* ── I_StartFrame / I_StartTic ────────────────────────────────────── */

// noinline + empty asm: tools/frames_diff.py --mark I_StartFrame needs a call that exists in every build (D_DoomLoop start:
// the fb still shows the previous frame in stock and FB_RENDER builds alike, gametic is that frame's).
__attribute__((noinline)) void I_StartFrame(void)
{
    __asm__ volatile("");
}

void I_StartTic(void)
{
#if PAD
    I_PadTic();
#endif
}

/* ── I_AllocLow ──────────────────────────────────────────────────── */

byte *I_AllocLow(int length)
{
    extern void *_sbrk(ptrdiff_t);
    byte *mem = (byte *)_sbrk(length);
    if (mem == (byte *)-1)
        I_Error("I_AllocLow: out of memory (%d bytes)", length);
    memset(mem, 0, (size_t)length);
    return mem;
}

/* ── I_Tactile ───────────────────────────────────────────────────── */

void I_Tactile(int on, int off, int total)
{
    (void)on; (void)off; (void)total;
}

/* ── I_Error ─────────────────────────────────────────────────────── */

// Hardware palette builds: back to the console colours before an error screen.
static void console_colours(void)
{
#if FB_PAL_EN || FB_PAL_TAG
    fb_palette_console();
#endif
}

void I_Error(char *error, ...)
{
#if LOADING_ANIM
    menu_loading_stop();                // the report goes onto the screen
#endif
    va_list ap;
    console_colours();
    fbcon_goto(0, 0);
    fbcon_colour(FB_RED, FB_BLACK);
    va_start(ap, error);
    fprintf(stderr, "I_Error: ");
    vfprintf(stderr, error, ap);
    fprintf(stderr, "\n");
    va_end(ap);
    fflush(stderr);

    /* Attempt a clean shutdown before hanging. */
    if (demorecording)
        G_CheckDemoStatus();
    D_QuitNetGame();
    I_ShutdownGraphics();

    while (1)
        __asm__ volatile("wfi");
}

/* ── trap_report ─────────────────────────────────────────────────── */
/* Non-ecall exceptions (start.S): show cause/pc/tval, then wfi.      */

void trap_report(uint32_t cause, uint32_t epc, uint32_t tval)
{
#if LOADING_ANIM
    menu_loading_stop();                // the report goes onto the screen
#endif
    console_colours();
    fbcon_goto(0, 0);
    fbcon_colour(FB_RED, FB_BLACK);
    fbcon_printf("TRAP C%lX PC%08lX\nTVAL %08lX\n", (unsigned long)cause,
                 (unsigned long)epc, (unsigned long)tval);
    while (1)
        __asm__ volatile("wfi");
}

/* ── I_Quit ──────────────────────────────────────────────────────── */
/* QUIT_RESTART=1 (Makefile default): Quit Game restarts from the flash reset vector, i.e. the image at flash 0
 * (Doom itself, or the boot selector of a multi-game flash) boots again as from power-on: start.S resets the PSRAM
 * mode and reloads .data/.bss, main reloads the bitstream. First the quit sound plays (vanilla: I_WaitVBL(105) =
 * 1.5 s at 70 Hz, a no-op here), then irqs and the audio core stop. QUIT_RESTART=0: vanilla, the CPU sleeps. */
#ifndef QUIT_RESTART
#define QUIT_RESTART 1
#endif
#define QUIT_SOUND_MS     1500u
#define RESET_VECTOR_OFS  0x80u        /* cv32e40x __boot_address of the image at flash 0 */
#define MSTATUS_MIE_BIT   (1u << 3)
#define QUIT_MS_PER_S     1000u

/* SOUND=1: i_sound_pwm.c stops the audio core and its irq. */
__attribute__((weak)) void snd_quiesce(void) {}

void I_Quit(void)
{
    D_QuitNetGame();
    M_SaveDefaults();
    I_ShutdownGraphics();
#if QUIT_RESTART
    cpu_spin_cycles(F_CPU / QUIT_MS_PER_S * QUIT_SOUND_MS);
    __asm__ volatile("csrc mstatus, %0" ::"r"(MSTATUS_MIE_BIT));
    __asm__ volatile("csrw mie, zero");
    snd_quiesce();
#if MENU
    menu_mark_return();                 // the menu waits for a press, no countdown
#endif
#if CFG_SKIP_SAME
    fab_cfg_handoff_write();            // same bitstream: the next boot keeps the fabric (no VGA re-lock)
#endif
    ((void (*)(void))(FLASH_BASE + RESET_VECTOR_OFS))();
#endif
    while (1)
        __asm__ volatile("wfi");
}
