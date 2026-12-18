// SPDX-License-Identifier: GPL-2.0-or-later
// SPDX-FileCopyrightText: 2021 Sylvain Munaut
// SPDX-FileCopyrightText: 2026 Marcel Jung
/*
 * i_video.c — greyhound_v1 video on the designer's vga_framebuffer_periph
 * (160x120, 1 byte/px, see ../common/fb.h). Doom's 320x200 screens[0] is 2x2
 * subsampled to 160x100 and centred vertically. palette_map (SRAM) holds the
 * fabric pixel byte per Doom palette index, incl. the dither lsbs.
 * The renderer fills only the shown pixels (engine/r_rows.h): low detail =
 * even columns, and only the sampled rows.
 * No vsync: occasional tearing.
 */

#include <stdint.h>
#include <string.h>

#include "doomdef.h"
#include "doomstat.h"
#include "i_system.h"
#include "v_video.h"
#include "i_video.h"
#include "r_main.h"
#include "r_rows.h"
#include "w_xip.h"

#include "greyhound_v1.h"
#include "fb.h"
#include "fb_screen.h"

#ifndef PALETTE_MAP_LUT
#define PALETTE_MAP_LUT 0   // 1: perceptual-nearest palette_lut (Makefile PALETTE_MAP=lut); 0: per-channel rounding
#endif
#if PALETTE_MAP_LUT
#include "palette_lut.h"
#endif

#ifndef FRAME_LOG
#define FRAME_LOG 0
#endif
#ifndef FRAME_MARK
#define FRAME_MARK 0
#endif
#if FRAME_LOG
#include <soc.h>
#include <EF_UART.h>
#endif

#define SUBSAMPLE    2U
#define FUZZ_COLORMAP_OFS (6U * 256U)   // colormap 6 of 0-31: the spectre darkening (engine/r_draw.c)
#ifdef VIDEO_FULLSCREEN
// All 120 fb rows (4:3, as on a CRT): fb row y shows Doom row y * 200 / 120.
#define VIDEO_HEIGHT FB_HEIGHT
#else
#define VIDEO_HEIGHT (DOOM_SCREEN_HEIGHT / SUBSAMPLE)
#endif
#define VIDEO_Y0     ((FB_HEIGHT - VIDEO_HEIGHT) / 2U)
_Static_assert(VIDEO_HEIGHT == DISPLAY_ROWS, "renderer and I_FinishUpdate must agree on the shown rows");
#define PX_PER_WORD  4U
#define BYTE_BITS    8U
#define BYTE_MASK    0xFFU
// Source bytes kept from each 32-bit word of screens[0]: 0 and 2.
#define SRC_KEEP_HI_SHIFT (SUBSAMPLE * BYTE_BITS)

// 8-bit channel -> 7 shades: even = solid level, odd = dither of level and level-1.
#define CH_IN_MAX      255U
#define CH_SHADES      (2U * FB_CH_MASK + 1U)
#define CH_ROUND       (CH_IN_MAX / 2U)

uint8_t palette_map[DOOM_PALETTE_ENTRIES]
    __attribute__((section(".sram_data")));

#if DITHER
uint8_t palette_dmap[DITHER_MAPS * DOOM_PALETTE_ENTRIES]
    __attribute__((section(".sram_data")));
#endif

extern int detailLevel;
extern int screenblocks;

#ifdef RENDER_HIGH_DETAIL
#define RENDER_DETAIL_LEVEL 0
#else
#define RENDER_DETAIL_LEVEL 1   // low: 160 columns, only every 2nd column is shown anyway
#endif

#if FRAME_LOG
// FRAME_LOG=N (N >= 1): one UART line "FT <gametic> <frames> <cycles>" every N frames. gametic = at the
// start of the first frame of the group (rvsim -K key), cycles = mcycle from the first frame's I_FinishUpdate
// entry (rvsim -m marker) to the last one's, without the time the line itself takes.
// The UART TX pad is dead on the die we tested: log_putc is the one output function, frame_mark() the per-frame hook.
#define LOG_TAG       "FT "
#define LOG_SEP       ' '
#define LOG_EOL       '\n'
#define DEC_BASE      10U
#define U64_DEC_DIGITS 20U

static void log_putc(char c)
{
    EF_UART_writeChar(UART0_BASE, c);
}

static void log_str(const char *s)
{
    while (*s)
        log_putc(*s++);
}

static void log_u64(uint64_t v)
{
    char digits[U64_DEC_DIGITS];
    unsigned n = 0;
    do {
        digits[n++] = (char)('0' + v % DEC_BASE);
        v /= DEC_BASE;
    } while (v);
    while (n)
        log_putc(digits[--n]);
}

static uint64_t cycles64(void)
{
    uint32_t hi, lo, hi2;
    do {
        __asm__ volatile("rdcycleh %0" : "=r"(hi));
        __asm__ volatile("rdcycle %0" : "=r"(lo));
        __asm__ volatile("rdcycleh %0" : "=r"(hi2));
    } while (hi != hi2);
    return ((uint64_t)hi << 32) | lo;
}

static void frame_log_line(void)
{
    static uint64_t group_start;
    static int group_tic;
    static unsigned frames;
    static int started;

    uint64_t now = cycles64();
    if (!started) {
        started = 1;
        group_start = now;
        group_tic = gametic;
        return;
    }
    if (++frames < FRAME_LOG)
        return;
    log_str(LOG_TAG);
    log_u64((uint64_t)(unsigned)group_tic);
    log_putc(LOG_SEP);
    log_u64(frames);
    log_putc(LOG_SEP);
    log_u64(now - group_start);
    log_putc(LOG_EOL);
    frames = 0;
    group_start = cycles64();
    group_tic = gametic;
}
#else
static inline void frame_log_line(void) {}
#endif

#if FRAME_MARK
#include "frame_mark.h"
#else
static inline void frame_strobe(void) {}
#endif

// Per-frame hook, first thing in I_FinishUpdate (rvsim's -m marker pc).
static inline void frame_mark(void)
{
    frame_strobe();
    frame_log_line();
}

void I_InitGraphics(void)
{
    /* fb_init (bitstream + CPU_IF) ran in main; drop the boot log. */
    fb_clear(FB_BLACK);
    usegamma = 1;
    detailLevel = RENDER_DETAIL_LEVEL;
#if WAD_FAB
    W_FabEnable();
#endif
    R_SetViewSize(screenblocks, detailLevel);
}

void I_ShutdownGraphics(void)
{
}

#if !(FB_PAL_EN || FB_PAL_TAG)   // RGB332 fb mapping (hardware palette builds upload PLAYPAL instead)
static unsigned blue_level(uint8_t v)
{
    return (v * FB_CH_MASK + CH_ROUND) / CH_IN_MAX;
}

#if PALETTE_MAP_LUT
// Non-grey colours take the perceptually nearest fb byte from palette_lut (tools/gen_palette_lut.py).
static unsigned lut_index(uint8_t r, uint8_t g, uint8_t b)
{
    const unsigned drop = BYTE_BITS - PALETTE_LUT_BITS;
    return ((unsigned)(r >> drop) << (2U * PALETTE_LUT_BITS)) | ((unsigned)(g >> drop) << PALETTE_LUT_BITS) |
           (unsigned)(b >> drop);
}
#else
static unsigned shade(uint8_t v)
{
    return (v * (CH_SHADES - 1U) + CH_ROUND) / CH_IN_MAX;
}

static unsigned level(unsigned s)
{
    return (s + 1U) / 2U;
}

static unsigned solid(unsigned s)
{
    return !(s & 1U);
}
#endif
#endif

// Greys (R=G=B) use only the levels where red, green and blue agree (lsbs set: solid, no dither), so they stay neutral.
// PALETTE_MAP_LUT=0 (default): per-channel rounding. =1: lookup table (looked worse on the monitor: many parts grey).
#if FB_PAL_EN || FB_PAL_TAG
#if DITHER
#error "DITHER needs the RGB332 fb (no hardware palette)"
#endif
#define PAL_CH_MAX   15U          // 4-bit channel
#define PAL_R_SHIFT  8U
#define PAL_G_SHIFT  4U

static uint32_t ch4(uint8_t v)
{
    return (v * PAL_CH_MAX + CH_ROUND) / CH_IN_MAX;
}
#endif

void I_SetPalette(byte *palette)
{
#if FB_PAL_EN || FB_PAL_TAG
    // Hardware palette: the fb byte is the Doom colour index itself; PLAYPAL (gamma applied) -> 0x0RGB.
    for (unsigned i = 0; i < DOOM_PALETTE_ENTRIES; i++) {
        uint32_t r = ch4(gammatable[usegamma][*palette++]);
        uint32_t g = ch4(gammatable[usegamma][*palette++]);
        uint32_t b = ch4(gammatable[usegamma][*palette++]);
        fb_palette_set(i, r << PAL_R_SHIFT | g << PAL_G_SHIFT | b);
        palette_map[i] = (uint8_t)i;
    }
    fb_palette_enable(true);
#else
    for (unsigned i = 0; i < DOOM_PALETTE_ENTRIES; i++) {
        uint8_t r8 = gammatable[usegamma][*palette++];
        uint8_t g8 = gammatable[usegamma][*palette++];
        uint8_t b8 = gammatable[usegamma][*palette++];
        if (r8 == g8 && g8 == b8) {
            unsigned v = blue_level(b8);
            palette_map[i] = FB_RGB(v, v, v);
            continue;
        }
#if PALETTE_MAP_LUT
        palette_map[i] = palette_lut[lut_index(r8, g8, b8)];
#else
        unsigned r = shade(r8);
        unsigned g = shade(g8);
        palette_map[i] = (uint8_t)((solid(r) << FB_RED_LSB_SHIFT) | (solid(g) << FB_GREEN_LSB_SHIFT) |
                                   (level(r) << FB_RED_SHIFT) | (level(g) << FB_GREEN_SHIFT) |
                                   (blue_level(b8) << FB_BLUE_SHIFT));
#endif
    }
#endif
#if DITHER
    // Per-channel rounding of colour + offset; offsets are the 2x2 Bayer thresholds (rank 0,2,3,1 by row&1, col&1)
    // of a 85-wide level step: -3/8, +1/8, +3/8, -1/8 steps.
    static const int dither_offset[DITHER_MAPS] = {-32, 11, 32, -11};
    const byte *p = palette - 3 * DOOM_PALETTE_ENTRIES;   // palette was advanced by the loop above
    for (unsigned i = 0; i < DOOM_PALETTE_ENTRIES; i++, p += 3)
        for (unsigned k = 0; k < DITHER_MAPS; k++) {
            unsigned lv[3];
            for (unsigned c = 0; c < 3; c++) {
                int v = (int)gammatable[usegamma][p[c]] + dither_offset[k];
                v = v < 0 ? 0 : v > (int)CH_IN_MAX ? (int)CH_IN_MAX : v;
                lv[c] = blue_level((uint8_t)v);
            }
            palette_dmap[(k << DITHER_MAP_SHIFT) + i] = FB_RGB(lv[0], lv[1], lv[2]);
        }
#endif
#if FB_RENDER && FB_READS
    if (colormaps)
        FB_BuildFuzzMap(colormaps + FUZZ_COLORMAP_OFS);
#endif
#if FB_RENDER
    FB_PaletteChanged();
#endif
}

static uint32_t pick2(uint32_t w)
{
    return palette_map[w & BYTE_MASK] |
           ((uint32_t)palette_map[(w >> SRC_KEEP_HI_SHIFT) & BYTE_MASK] << BYTE_BITS);
}

// Blank the bands above/below the 160x100 picture (boot log leftovers).
static void clear_borders(void)
{
    fb_fill_rect(0, 0, FB_WIDTH, (int)VIDEO_Y0, FB_BLACK);
    fb_fill_rect(0, (int)(VIDEO_Y0 + VIDEO_HEIGHT), FB_WIDTH, (int)(FB_HEIGHT - VIDEO_Y0 - VIDEO_HEIGHT),
                 FB_BLACK);
}

void I_FinishUpdate(void)
{
    frame_mark();
#if FB_RENDER
    if (!FB_FrameShown())
    {
#if FRAME_MARK >= 2
        frame_strobe();
#endif
        return;   // drawn straight into the fb
    }
#endif
    static int borders_clean;
    if (!borders_clean) {
        clear_borders();
        borders_clean = 1;
    }
    volatile uint32_t *dst = (volatile uint32_t *)(fb_mem() + VIDEO_Y0 * FB_WIDTH);
    const unsigned src_words_per_line = DOOM_SCREEN_WIDTH / sizeof(uint32_t);

    for (unsigned y = 0; y < VIDEO_HEIGHT; y++) {
        const uint32_t *src = (const uint32_t *)screens[0] +
                              (y * DOOM_SCREEN_HEIGHT / VIDEO_HEIGHT) * src_words_per_line;
        for (unsigned x = 0; x < FB_WIDTH; x += PX_PER_WORD) {
            uint32_t lo = pick2(*src++);
            uint32_t hi = pick2(*src++);
            *dst++ = lo | (hi << (2U * BYTE_BITS));
        }
    }
#if FRAME_MARK >= 2
    frame_strobe();
#endif
}

void I_UpdateNoBlit(void)
{
#if FB_RENDER
    fb_view = FB_Direct();   // the view drawers of this frame
#endif
}

void I_WaitVBL(int count)
{
    (void)count;
}

// For the wipe, which shifts rows: if the screen holds the 3D view (wipegamestate = the state
// on screen), view rows the renderer skipped copy the nearest drawn row.
void I_ReadScreen(byte *scr)
{
    memcpy(scr, screens[0], SCREENWIDTH * SCREENHEIGHT);
    if (wipegamestate != GS_LEVEL || automapactive)
        return;
    for (int r = viewwindowy; r < viewwindowy + viewheight; r++) {
        if (R_RowDrawn(r))
            continue;
        int src = DRAW_ROW(DRAWN_BEFORE(r) - 1);   // drawn row above
        if (src < viewwindowy)
            src = DRAW_ROW(DRAWN_BEFORE(r));        // drawn row below
        memcpy(scr + r * SCREENWIDTH + viewwindowx, screens[0] + src * SCREENWIDTH + viewwindowx,
               (size_t)scaledviewwidth);
    }
}
