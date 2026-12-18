// SPDX-License-Identifier: GPL-2.0-or-later
// SPDX-FileCopyrightText: 2021 Sylvain Munaut
// SPDX-FileCopyrightText: 2026 Marcel Jung
/*
 * i_video.c — FazyRV ExoTiny video: 160x120 (VIDEO_FULLSCREEN, Doom row y * 200 / 120) or 160x100 in the
 * middle of the ILI9341 (lcd.c), RGB565 over the ExoTiny SPI master. VIDEO_SCALE 2: each shown pixel and row sent
 * twice (320x240 / 320x200; default 1 = no scaling). VIDEO_BAR_FULL (needs VIDEO_SCALE 2): the status bar rows
 * (screens[0] rows ST_Y.., drawn full-res by V_DrawPatch) sent at 320x32, each pixel once. Low detail: only even
 * Doom columns are drawn/shown (bytes 0 and 2 of each screens[0] word), only the shown rows are drawn
 * (engine r_rows.h). VIDEO_PIC_FULL (needs VIDEO_BAR_FULL, 240 LCD rows): outside GS_LEVEL (title, demo
 * screens, intermission, finale; drawn full-res by V_DrawPatch) all 320x200 screens[0] pixels stretched to
 * 320x240: each pixel once, LCD row r = source row r * 200 / 240 (nearest row repeat). Palette and pixel output:
 * the board's video_out.h (platform/gf180/doom: palette port).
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
#include "st_stuff.h"

#include "exotiny.h"
#include <lcd.h>         /* <>: the board directory (-I.) first, also for gf180 */
#include <video_out.h>

#ifndef VIDEO_SCALE
#define VIDEO_SCALE  1
#endif
#if VIDEO_SCALE != 1 && VIDEO_SCALE != 2
#error "VIDEO_SCALE: 1 or 2"
#endif

#ifndef VIDEO_BAR_FULL
#define VIDEO_BAR_FULL 0
#endif
#if VIDEO_BAR_FULL && VIDEO_SCALE != 2
#error "VIDEO_BAR_FULL needs VIDEO_SCALE 2"
#endif

/* VIDEO_HIRES (needs VIDEO_BAR_FULL; engine RENDER_FULL_COLS = high detail): 1 = all 320 columns, shown rows
 * doubled; 2 = all 320x200 screens[0] pixels 1:1 (engine RENDER_ALL_ROWS). */
#ifndef VIDEO_HIRES
#define VIDEO_HIRES  0
#endif
#if VIDEO_HIRES && !VIDEO_BAR_FULL
#error "VIDEO_HIRES needs VIDEO_BAR_FULL"
#endif
#if VIDEO_HIRES == 2 && !defined(RENDER_ALL_ROWS)
#error "VIDEO_HIRES 2 needs RENDER_ALL_ROWS"
#endif
#ifndef VIDEO_PIC_FULL
#define VIDEO_PIC_FULL 0
#endif
#if VIDEO_PIC_FULL && (!VIDEO_BAR_FULL || VIDEO_HIRES == 2)
#error "VIDEO_PIC_FULL needs VIDEO_BAR_FULL and not VIDEO_HIRES 2"
#endif
/* VIDEO_BAR_SKIP (engine v_video.h, needs VIDEO_BAR_FULL): the bar rows are sent only when v_bar_dirty (screens[0]
 * bar rows drawn, palette changed, full-screen picture shown, view over the bar rows); else the LCD keeps them. */
#if VIDEO_BAR_SKIP && !VIDEO_BAR_FULL
#error "VIDEO_BAR_SKIP needs VIDEO_BAR_FULL"
#endif
/* VIDEO_BORDER_SKIP (engine v_video.h): game-area rows/columns outside the 3D view window are sent only when
 * v_border_dirty (border, menu, message on/off, automap, wipe drawn; palette, view size or gamestate changed); else
 * only the view window is sent and the LCD keeps the border. */
#ifndef VIDEO_BORDER_SKIP
#define VIDEO_BORDER_SKIP 0
#endif
#if VIDEO_BORDER_SKIP && (!VIDEO_BAR_FULL || VIDEO_HIRES == 2)
#error "VIDEO_BORDER_SKIP needs VIDEO_BAR_FULL and not VIDEO_HIRES 2"
#endif
/* VIDEO_HUD_FULL (engine hu_msg_shown): while the HUD message is shown in the top border (viewwindowy >=
 * HUD_SRC_ROWS), the shown rows over source rows 0..HUD_SRC_ROWS-1 are replaced by those rows at all 320 columns,
 * each source row once or twice (nearest, same LCD rows); the rest of the picture as before. */
#ifndef VIDEO_HUD_FULL
#define VIDEO_HUD_FULL 0
#endif
#if VIDEO_HUD_FULL && (!VIDEO_BAR_FULL || VIDEO_HIRES)
#error "VIDEO_HUD_FULL needs VIDEO_BAR_FULL and not VIDEO_HIRES"
#endif
#if VIDEO_HIRES
#define VIEW_PUT     video_put_x1
#else
#define VIEW_PUT     video_put_x2
#endif
#define FULL_WORDS   (DOOM_SCREEN_WIDTH * DOOM_SCREEN_HEIGHT / sizeof(uint32_t))

#define SUBSAMPLE    2U
#define VIDEO_W      (DOOM_SCREEN_WIDTH / SUBSAMPLE)
#define VIDEO_HEIGHT DISPLAY_ROWS
#define OUT_W        (VIDEO_W * VIDEO_SCALE)
#if VIDEO_BAR_FULL
#define BAR_Y0       ((unsigned)ST_Y)
#define BAR_ROWS     ((unsigned)(ST_HEIGHT))
/* shown rows above the bar (row_off[y] < BAR_Y0), then the bar 1:1 */
#define VIEW_ROWS    ((BAR_Y0 * VIDEO_HEIGHT + DOOM_SCREEN_HEIGHT - 1U) / DOOM_SCREEN_HEIGHT)
#define OUT_H        (VIEW_ROWS * VIDEO_SCALE + BAR_ROWS)
#define BAR_WORDS_PER_ROW (DOOM_SCREEN_WIDTH / sizeof(uint32_t))
_Static_assert(BAR_Y0 + BAR_ROWS == DOOM_SCREEN_HEIGHT, "bar = bottom screens[0] rows");
_Static_assert(DOOM_SCREEN_WIDTH == OUT_W, "bar row = one LCD row");
#else
#define VIEW_ROWS    VIDEO_HEIGHT
#define OUT_H        (VIDEO_HEIGHT * VIDEO_SCALE)
#endif
#if VIDEO_HUD_FULL
#define HUD_SRC_ROWS 8U   /* HU_MSGY 0 + one line: STCFN font height 7 + 1 */
#define HUD_SHOWN    ((HUD_SRC_ROWS * VIDEO_HEIGHT + DOOM_SCREEN_HEIGHT - 1U) / DOOM_SCREEN_HEIGHT)   /* row_off < it */
#define HUD_LCD_ROWS (HUD_SHOWN * VIDEO_SCALE)
#define ROW_WORDS    (DOOM_SCREEN_WIDTH / sizeof(uint32_t))
_Static_assert(HUD_LCD_ROWS >= HUD_SRC_ROWS, "every message row shown");
static uint32_t hud_off[HUD_LCD_ROWS];
#endif
#define VIDEO_X0     ((LCD_W - OUT_W) / 2U)
#define VIDEO_Y0     ((LCD_H - OUT_H) / 2U)
#define SRC_WORDS_PER_ROW (VIDEO_W / 2U)   /* one source word (4 px) -> 2 shown px */
#define SRC_LO_MASK  ((1UL << VIDEO_SRC_HI) - 1U)   /* bytes 0-1 of a source word: shown pixel 0 */
_Static_assert(OUT_W <= LCD_W && OUT_H <= LCD_H, "scaled picture larger than the LCD");

#ifdef VIDEO_ROW_X2
_Static_assert(SRC_WORDS_PER_ROW % VIDEO_ROW_STEP == 0, "row sender: whole passes");
#endif
#if defined(VIDEO_ROW_X1) && VIDEO_BAR_FULL
_Static_assert(BAR_ROWS * BAR_WORDS_PER_ROW % VIDEO_ROW_STEP == 0, "row sender: whole passes");
#endif

#if VIDEO_SCALE == 2 && !defined(VIDEO_PUT_X2)
/* Both shown pixels of a source word, each twice (a a b b): pixel copied into both shown byte lanes.
 * video_out.h may give a faster one (VIDEO_PUT_X2). */
static inline void video_put_x2(uint32_t w)
{
    video_put(w << VIDEO_SRC_HI | (w & SRC_LO_MASK));
    video_put(w >> VIDEO_SRC_HI | (w & ~SRC_LO_MASK));
}
#endif

#if VIDEO_BAR_FULL && !defined(VIDEO_PUT_X1)
/* All 4 pixels of a source word, in order: bytes 0,1 then 2,3 into the shown lanes (0, 2). */
#define SRC_BYTE_BITS 8U
#define SRC_BYTE_MASK  ((1UL << SRC_BYTE_BITS) - 1U)
static inline void video_put_x1(uint32_t w)
{
    video_put((w & SRC_BYTE_MASK) | (w >> SRC_BYTE_BITS & SRC_BYTE_MASK) << VIDEO_SRC_HI);
    video_put((w >> VIDEO_SRC_HI & SRC_BYTE_MASK) | (w >> SRC_BYTE_BITS & (SRC_BYTE_MASK << VIDEO_SRC_HI)));
}
#endif

#if VIDEO_PIC_FULL
#define PIC_ROWS     LCD_H        /* full-screen picture: the whole LCD */
#define PIC_WORDS_PER_ROW (DOOM_SCREEN_WIDTH / sizeof(uint32_t))
#define BLACK_WORD   0U           /* palette index 0 = black (PLAYPAL 0) */
#define PX_PER_PUT   2U           /* video_put: two shown pixels */
_Static_assert(DOOM_SCREEN_WIDTH == LCD_W, "picture row = one LCD row");
_Static_assert(DOOM_SCREEN_HEIGHT <= PIC_ROWS, "picture rows only repeat");
#ifdef VIDEO_ROW_X1
_Static_assert(PIC_WORDS_PER_ROW % VIDEO_ROW_STEP == 0, "row sender: whole passes");
#endif

/* All screens[0] rows, LCD row r = source row r * DOOM_SCREEN_HEIGHT / PIC_ROWS (step counter, no divide). */
static void pic_full(void)
{
    lcd_pixels_begin(0U, 0U, LCD_W, PIC_ROWS);
    const uint32_t *row = (const uint32_t *)screens[0];
    unsigned acc = 0;
    for (unsigned r = 0; r < PIC_ROWS; r++) {
#ifdef VIDEO_ROW_X1
        video_row_x1(row, PIC_WORDS_PER_ROW);
#else
        const uint32_t *src = row;
        for (unsigned x = 0; x < PIC_WORDS_PER_ROW; x++)
            video_put_x1(*src++);
#endif
        acc += DOOM_SCREEN_HEIGHT;
        if (acc >= PIC_ROWS) {
            acc -= PIC_ROWS;
            row += PIC_WORDS_PER_ROW;
        }
    }
}

/* LCD rows [y0, y0 + h) to black (rows outside the game picture after a full-screen picture). */
static void rows_black(unsigned y0, unsigned h)
{
    if (!h)
        return;
    lcd_pixels_begin(0U, y0, LCD_W, h);
    for (unsigned i = 0; i < h * LCD_W / PX_PER_PUT; i++)
        video_put(BLACK_WORD);
}
#endif

#define R_BITS 5U
#define G_BITS 6U
#define B_BITS 5U
#define CH_BITS 8U
#define R_SHIFT (G_BITS + B_BITS)
#define G_SHIFT B_BITS

extern int detailLevel;
extern int screenblocks;

#ifdef RENDER_HIGH_DETAIL
#define RENDER_DETAIL_LEVEL 0
#else
#define RENDER_DETAIL_LEVEL 1
#endif

static uint32_t row_off[VIDEO_HEIGHT];

void I_InitGraphics(void)
{
    for (unsigned y = 0; y < VIDEO_HEIGHT; y++)
        row_off[y] = (y * DOOM_SCREEN_HEIGHT / VIDEO_HEIGHT) * DOOM_SCREEN_WIDTH;
#if VIDEO_HUD_FULL
    for (unsigned r = 0; r < HUD_LCD_ROWS; r++)
        hud_off[r] = (r * HUD_SRC_ROWS / HUD_LCD_ROWS) * DOOM_SCREEN_WIDTH;
#endif
    detailLevel = RENDER_DETAIL_LEVEL;
    R_SetViewSize(screenblocks, detailLevel);
}

void I_ShutdownGraphics(void)
{
}

void I_SetPalette(byte *palette)
{
    for (unsigned i = 0; i < DOOM_PALETTE_ENTRIES; i++) {
        unsigned r = gammatable[usegamma][*palette++];
        unsigned g = gammatable[usegamma][*palette++];
        unsigned b = gammatable[usegamma][*palette++];
        uint32_t c = (r >> (CH_BITS - R_BITS)) << R_SHIFT | (g >> (CH_BITS - G_BITS)) << G_SHIFT |
                     (b >> (CH_BITS - B_BITS));
        video_pal_set(i, c);
    }
#if VIDEO_BAR_SKIP
    v_bar_dirty = 1;   /* the LCD bar has the old colours */
#endif
#if VIDEO_BORDER_SKIP
    v_border_dirty = 1;
#endif
}

#if VIDEO_BORDER_SKIP
#define WIN_ALIGN_PX 8   /* window: whole source words, even word count (row senders) */
static int win_x = -1, win_y, win_w, win_h, win_ok;
static unsigned win_r0, win_r1;   /* shown rows over the view window */

/* 1: only the view window needs sending (border rows unchanged on the LCD). */
static int border_clean(void)
{
    static gamestate_t sent_state = -1;
    if (viewwindowx != win_x || viewwindowy != win_y || scaledviewwidth != win_w || viewheight != win_h) {
        win_x = viewwindowx;
        win_y = viewwindowy;
        win_w = scaledviewwidth;
        win_h = viewheight;
        unsigned top = (unsigned)win_y * DOOM_SCREEN_WIDTH, bot = (unsigned)(win_y + win_h) * DOOM_SCREEN_WIDTH;
        for (win_r0 = 0; win_r0 < VIEW_ROWS && row_off[win_r0] < top; win_r0++)
            ;
        for (win_r1 = win_r0; win_r1 < VIEW_ROWS && row_off[win_r1] < bot; win_r1++)
            ;
        win_ok = win_y + win_h <= (int)BAR_Y0 && win_x % WIN_ALIGN_PX == 0 && win_w % WIN_ALIGN_PX == 0 &&
                 win_r1 > win_r0;
        v_border_dirty = 1;
    }
    if (gamestate != sent_state) {
        sent_state = gamestate;
        v_border_dirty = 1;
    }
    if (v_border_dirty || !win_ok) {
        v_border_dirty = 0;
        return 0;
    }
    return 1;
}

static void window_send(void)
{
    unsigned words = (unsigned)win_w / sizeof(uint32_t);
    lcd_pixels_begin(VIDEO_X0 + (unsigned)win_x, VIDEO_Y0 + win_r0 * VIDEO_SCALE, (unsigned)win_w,
                     (win_r1 - win_r0) * VIDEO_SCALE);
    for (unsigned y = win_r0; y < win_r1; y++)
        for (unsigned rep = 0; rep < VIDEO_SCALE; rep++) {
            const uint32_t *src = (const uint32_t *)(screens[0] + row_off[y] + win_x);
#if defined(VIDEO_ROW_X2) && !VIDEO_HIRES
            video_row_x2(src, words);
#else
            for (unsigned x = 0; x < words; x++)
                VIEW_PUT(*src++);
#endif
        }
}
#endif

#if VIDEO_HUD_FULL
/* message rows at 320 columns (full send, message shown): returns the first shown row still to send */
static unsigned hud_send(void)
{
    if (!hu_msg_shown || gamestate != GS_LEVEL || viewwindowy < (int)HUD_SRC_ROWS)
        return 0;
    for (unsigned r = 0; r < HUD_LCD_ROWS; r++) {
        const uint32_t *src = (const uint32_t *)(screens[0] + hud_off[r]);
#ifdef VIDEO_ROW_X1
        video_row_x1(src, ROW_WORDS);
#else
        for (unsigned x = 0; x < ROW_WORDS; x++)
            video_put_x1(*src++);
#endif
    }
    return HUD_SHOWN;
}
#define VIEW_Y_FIRST hud_send()
#else
#define VIEW_Y_FIRST 0
#endif

/* rvsim's -m frame marker: keep it a real function. */
__attribute__((noinline)) void I_FinishUpdate(void)
{
#if VIDEO_HIRES == 2
    lcd_pixels_begin(VIDEO_X0, (LCD_H - DOOM_SCREEN_HEIGHT) / 2U, DOOM_SCREEN_WIDTH, DOOM_SCREEN_HEIGHT);
    const uint32_t *full = (const uint32_t *)screens[0];
    for (unsigned i = 0; i < FULL_WORDS; i++)
        video_put_x1(*full++);
    return;
#endif
#if VIDEO_PIC_FULL
    static int pic_shown;
    if (gamestate != GS_LEVEL) {
        pic_full();
        pic_shown = 1;
#if VIDEO_BAR_SKIP
        v_bar_dirty = 1;
#endif
#if VIDEO_BORDER_SKIP
        v_border_dirty = 1;
#endif
        return;
    }
    if (pic_shown) {   /* game picture is shorter: clear the picture's border rows once */
        rows_black(0U, VIDEO_Y0);
        rows_black(VIDEO_Y0 + OUT_H, LCD_H - VIDEO_Y0 - OUT_H);
        pic_shown = 0;
    }
#endif
#if VIDEO_BORDER_SKIP
    if (border_clean()) {
        window_send();
#if VIDEO_BAR_SKIP
        if (!v_bar_dirty)
            return;
#endif
        lcd_pixels_begin(VIDEO_X0, VIDEO_Y0 + VIEW_ROWS * VIDEO_SCALE, OUT_W, BAR_ROWS);
    } else
#endif
    {
        lcd_pixels_begin(VIDEO_X0, VIDEO_Y0, OUT_W, OUT_H);
        for (unsigned y = VIEW_Y_FIRST; y < VIEW_ROWS; y++) {
#if VIDEO_SCALE == 1
            const uint32_t *src = (const uint32_t *)(screens[0] + row_off[y]);
            for (unsigned x = 0; x < SRC_WORDS_PER_ROW; x++)
                video_put(*src++);
#else
            for (unsigned rep = 0; rep < VIDEO_SCALE; rep++) {   /* row repeat: re-walk the source row */
                const uint32_t *src = (const uint32_t *)(screens[0] + row_off[y]);
#if defined(VIDEO_ROW_X2) && !VIDEO_HIRES
                video_row_x2(src, SRC_WORDS_PER_ROW);
#else
                for (unsigned x = 0; x < SRC_WORDS_PER_ROW; x++)
                    VIEW_PUT(*src++);
#endif
            }
#endif
        }
    }
#if VIDEO_BAR_FULL
#if VIDEO_BAR_SKIP
    if (!v_bar_dirty && viewwindowy + viewheight <= (int)BAR_Y0)
        return;
    v_bar_dirty = 0;
#endif
    const uint32_t *src = (const uint32_t *)(screens[0] + BAR_Y0 * DOOM_SCREEN_WIDTH);
#ifdef VIDEO_ROW_X1
    video_row_x1(src, BAR_ROWS * BAR_WORDS_PER_ROW);   /* bar rows are contiguous */
#else
    for (unsigned i = 0; i < BAR_ROWS * BAR_WORDS_PER_ROW; i++)   /* bar rows are contiguous */
        video_put_x1(*src++);
#endif
#endif
}

void I_UpdateNoBlit(void)
{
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
