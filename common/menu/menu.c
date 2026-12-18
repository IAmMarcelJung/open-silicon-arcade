// SPDX-License-Identifier: Apache-2.0
// menu.c — Greyhound boot menu (menu.h): the backend of the common menu core (menu_core.c) and loading engine
// (menu_load.c). Layout for the 160x120 fb: logo on top, the list in the 8x16 font (selected row on a MENU_HI bar),
// title, hint and countdown in the console's 5x7 font. Logo, title, colours and the countdown come from
// gen/menu_cfg.h (common/menu/menu_cfg.py, Makefile MENU_*). Default logo (MENU_LOGO_BUILTIN): FABulous drawn at fb
// resolution from rectangles and the font, no scaled bitmap. Runs before the game (fabric configured, no irqs).
#include <stdint.h>

#include "cpu.h"
#include "fb.h"
#include "fbcon.h"
#include "menu.h"
#include "menu_core.h"
#include "menu_load.h"
#include "font8x16.h"
#include "menu_cfg.h"
#if MENU_LOGO_BUILTIN
#include "menu_tagline.h"
#endif
#include "pad_uart.h"

#define MENU_FONT_W     8                       // font8x16.h: ASCII 32..126, one byte per row, MSB = left
#define MENU_FONT_H     16
#define MENU_FONT_FIRST 32
#define MENU_FONT_LAST  126

#if MENU_LOGO_BUILTIN
// FABulous chip icon: body frame + pins (MENU_HI), a CELLS x CELLS grid of squares (MENU_FG) whose bottom-left
// BIG x BIG cells form one square; then "FAB" (2x font) + "ULOUS" on one baseline, the tagline under the wordmark
// (MENU_HI; menu_tagline.h: 1-bit bitmap at fb resolution, font MENU_TAGLINE_FONT).
#define LOGO_Y          2
#define PIN_L           4
#define PIN_W           2
#define PIN_GAP         2                       // pin to body
#define PINS            4                       // per side
#define FRAME           2
#define MARGIN          2                       // frame to grid
#define CELL            4                       // square + 1 px gap
#define CELLS           5
#define BIG             3
#define GRID            (CELLS * CELL - 1)
#define BODY            (GRID + 2 * MARGIN + 2 * FRAME)
#define ICON            (BODY + 2 * (PIN_GAP + PIN_L))
#define PIN_PITCH       ((BODY - 2 * FRAME) / PINS)
#define ICON_X          4
#define WORD_GAP        5                       // icon to wordmark
#define WORD_SCALE      2
#define CAP_TOP         2                       // font8x16 capitals: rows CAP_TOP .. BASELINE-1
#define BASELINE        12
#define SMALL_GAP       3                       // "FAB" to "ULOUS"
#define TAG_GAP         3                       // wordmark baseline to the tagline
#define WORD_BIG        "FAB"
#define WORD_SMALL      "ULOUS"
#define WORD_X          (ICON_X + ICON + WORD_GAP)
#define WORD_Y          (LOGO_Y + (ICON - WORD_SCALE * BASELINE) / 2 - WORD_SCALE * CAP_TOP)
#define TAG_X           WORD_X
#define TAG_Y           (WORD_Y + WORD_SCALE * BASELINE + TAG_GAP)
#define TAG_BOTTOM      (TAG_Y + MENU_TAGLINE_H)
#define LOGO_BOTTOM     (TAG_BOTTOM > LOGO_Y + ICON ? TAG_BOTTOM : LOGO_Y + ICON)
#define LOGO_BLOCK_H    (LOGO_BOTTOM - LOGO_Y)
#define TAG_ROW_BYTES   ((MENU_TAGLINE_W + 7) / 8)
#else
#define LOGO_X          ((FB_WIDTH - MENU_LOGO_W) / 2)
#define LOGO_Y          0
#define LOGO_BLOCK_H    MENU_LOGO_H
#define LOGO_PX_PER_BYTE (8 / MENU_LOGO_BITS)
#define LOGO_PX_MASK    ((1u << MENU_LOGO_BITS) - 1u)
#endif
#define TITLE_ROW       ((LOGO_Y + LOGO_BLOCK_H + FBCON_CELL_H - 1) / FBCON_CELL_H)   // fbcon rows (8 px)
#define HINT_ROW        12
#define COUNT_ROW       13
#define LIST_Y          ((TITLE_ROW + 1) * FBCON_CELL_H + 2)
#define LIST_ROW_H      (MENU_FONT_H + 2)
#define LIST_ROWS_MAX   ((HINT_ROW * FBCON_CELL_H - LIST_Y) / LIST_ROW_H)   // visible entries (the list scrolls)
#define BAR_X           16
#define BAR_W           (FB_WIDTH - 2 * BAR_X)
#define TEXT_X          (BAR_X + MENU_FONT_W)
#define BG              ((uint8_t)MENU_BG)
#define FG              ((uint8_t)MENU_FG)
#define HI              ((uint8_t)MENU_HI)
#define PICK            (PAD_A | PAD_START)
#define ALL_HELD        0xFFFFu                 // until the first release: a held button is no press
#define RETURN_MAGIC    0x51554954u             // "QUIT"
#define CYC_PER_S       F_CPU
#define HINT            "UP/DOWN  A/START: PLAY"
#ifndef MENU_DEFAULT
#define MENU_DEFAULT    0                       // entry started by the countdown (and selected first)
#endif

// Survives the jump to the reset vector (SRAM, not cleared by start.S; random at power-up). HANDOFF_FIXED (multi-game
// flash, ../handoff.mk): at the SRAM address the selector and the games agree on (linker --defsym).
#if HANDOFF_FIXED
extern uint32_t menu_return_flag;
#define return_flag menu_return_flag
#else
static uint32_t return_flag __attribute__((section(".sram_noinit")));
#endif

void menu_mark_return(void)
{
    return_flag = RETURN_MAGIC;
}

static void glyph(int x, int y, char c, uint8_t fg, uint8_t bg)
{
    if (c < MENU_FONT_FIRST || c > MENU_FONT_LAST)
        c = ' ';
    const unsigned char *g = &font8x16[(c - MENU_FONT_FIRST) * MENU_FONT_H];
    for (int r = 0; r < MENU_FONT_H; r++)
        for (int b = 0; b < MENU_FONT_W; b++)
            fb_pixel(x + b, y + r, (g[r] >> (MENU_FONT_W - 1 - b)) & 1u ? fg : bg);
}

// Only the set pixels, scale x scale each (logo text).
static void glyph_ink(int x, int y, char c, uint8_t fg, int scale)
{
    if (c < MENU_FONT_FIRST || c > MENU_FONT_LAST)
        return;
    const unsigned char *g = &font8x16[(c - MENU_FONT_FIRST) * MENU_FONT_H];
    for (int r = 0; r < MENU_FONT_H; r++)
        for (int b = 0; b < MENU_FONT_W; b++)
            if ((g[r] >> (MENU_FONT_W - 1 - b)) & 1u)
                fb_fill_rect(x + b * scale, y + r * scale, scale, scale, fg);
}

static int text_ink(int x, int y, const char *s, uint8_t fg, int scale)
{
    for (; *s; s++, x += MENU_FONT_W * scale)
        glyph_ink(x, y, *s, fg, scale);
    return x;
}

#if MENU_LOGO_BUILTIN
static void logo(void)
{
    int bx = ICON_X + PIN_L + PIN_GAP, by = LOGO_Y + PIN_L + PIN_GAP;
    fb_fill_rect(bx, by, BODY, BODY, HI);
    fb_fill_rect(bx + FRAME, by + FRAME, BODY - 2 * FRAME, BODY - 2 * FRAME, BG);
    int off = FRAME + (BODY - 2 * FRAME - (PINS - 1) * PIN_PITCH - PIN_W) / 2;
    for (int i = 0; i < PINS; i++) {
        int p = off + i * PIN_PITCH;
        fb_fill_rect(bx + p, LOGO_Y, PIN_W, PIN_L, HI);                       // top
        fb_fill_rect(bx + p, by + BODY + PIN_GAP, PIN_W, PIN_L, HI);          // bottom
        fb_fill_rect(ICON_X, by + p, PIN_L, PIN_W, HI);                       // left
        fb_fill_rect(bx + BODY + PIN_GAP, by + p, PIN_L, PIN_W, HI);          // right
    }
    int gx = bx + FRAME + MARGIN, gy = by + FRAME + MARGIN;
    for (int r = 0; r < CELLS; r++)
        for (int c = 0; c < CELLS; c++)
            if (r < CELLS - BIG || c >= BIG)
                fb_fill_rect(gx + c * CELL, gy + r * CELL, CELL - 1, CELL - 1, FG);
    fb_fill_rect(gx, gy + (CELLS - BIG) * CELL, BIG * CELL - 1, BIG * CELL - 1, FG);
    int wx = text_ink(WORD_X, WORD_Y, WORD_BIG, FG, WORD_SCALE);
    text_ink(wx + SMALL_GAP, WORD_Y + (WORD_SCALE - 1) * BASELINE, WORD_SMALL, FG, 1);
    for (int y = 0; y < MENU_TAGLINE_H; y++)
        for (int x = 0; x < MENU_TAGLINE_W; x++)
            if ((menu_tagline[y * TAG_ROW_BYTES + x / 8] >> (7 - x % 8)) & 1u)
                fb_pixel(TAG_X + x, TAG_Y + y, HI);
}
#else
static void logo(void)
{
    const uint8_t *p = menu_logo;
    for (int y = 0; y < MENU_LOGO_H; y++)
        for (int x = 0; x < MENU_LOGO_W; x += LOGO_PX_PER_BYTE, p++)
            for (int i = 0; i < LOGO_PX_PER_BYTE; i++) {
                unsigned k = (*p >> ((LOGO_PX_PER_BYTE - 1 - i) * MENU_LOGO_BITS)) & LOGO_PX_MASK;
                fb_pixel(LOGO_X + x + i, LOGO_Y + y, menu_logo_fb[k < MENU_LOGO_COLOURS ? k : 0]);
            }
}
#endif

static void centred(int row, const char *s, uint8_t fg);

#if LOADING_ANIM
#define LOAD_BAR_Y      (COUNT_ROW * FBCON_CELL_H + 1)
#define LOAD_BAR_H      7
#define LOAD_BAR_W      (MENU_FONT_W * 16)
#define LOAD_FILL_W     (LOAD_BAR_W - 2)        // inside the frame
#define LOAD_TEXT       "STARTING "
#define EVENT_NL        '\n'
#define EVENT_DOT       '.'

static menu_load_t load;

__attribute__((weak)) void menu_loading_event(int idx) { (void)idx; }

#if LOADING_GRID && MENU_LOGO_BUILTIN
#define GRID_CELLS (CELLS * CELLS - BIG * BIG + 1)          // small squares + the big one
// Grid cells [menu_cells(from), menu_cells(to)) turn MENU_HI: row-major small squares, then the big one.
static void grid_fill(unsigned from, unsigned to)
{
    int gx = ICON_X + PIN_L + PIN_GAP + FRAME + MARGIN, gy = LOGO_Y + PIN_L + PIN_GAP + FRAME + MARGIN;
    unsigned k0 = menu_cells(from, GRID_CELLS), k1 = menu_cells(to, GRID_CELLS), k = 0;
    for (int r = 0; r < CELLS; r++)
        for (int c = 0; c < CELLS; c++) {
            if (r >= CELLS - BIG && c < BIG)
                continue;
            if (k >= k0 && k < k1)
                fb_fill_rect(gx + c * CELL, gy + r * CELL, CELL - 1, CELL - 1, HI);
            k++;
        }
    if (k >= k0 && k < k1)
        fb_fill_rect(gx, gy + (CELLS - BIG) * CELL, BIG * CELL - 1, BIG * CELL - 1, HI);
}
#endif

static void load_draw(unsigned from, unsigned to)
{
    int x0 = BAR_X + 1, a = (int)menu_cells(from, LOAD_FILL_W), b = (int)menu_cells(to, LOAD_FILL_W);
    fb_fill_rect(x0 + a, LOAD_BAR_Y + 1, b - a, LOAD_BAR_H - 2, HI);
#if LOADING_GRID && MENU_LOGO_BUILTIN
    grid_fill(from, to);
#endif
}

static void load_sink(char c)
{
    if (c == EVENT_NL || c == EVENT_DOT)
        menu_load_event(&load);
}

void menu_loading_start(const char *name, const unsigned char *pct, unsigned n)
{
    char line[MENU_LINE_MAX];
    menu_core_line(line, LOAD_TEXT, name);
    centred(HINT_ROW, line, HI);
    centred(COUNT_ROW, "", HI);
    fb_fill_rect(BAR_X, LOAD_BAR_Y, LOAD_BAR_W, LOAD_BAR_H, FG);
    fb_fill_rect(BAR_X + 1, LOAD_BAR_Y + 1, LOAD_BAR_W - 2, LOAD_BAR_H - 2, BG);
    menu_load_init(&load, load_draw, menu_loading_event, pct, n);
    menu_loading_event(load.idx);
    fbcon_set_sink(load_sink);
}

void menu_loading_step(void)
{
    load_sink(EVENT_DOT);
}

void menu_loading_stop(void)
{
    fbcon_set_sink(0);
}
#endif

static void centred(int row, const char *s, uint8_t fg)
{
    int n = 0;
    while (s[n])
        n++;
    fbcon_colour(BG, BG);               // blank the row
    fbcon_goto(0, row);
    for (int i = 0; i < FBCON_COLS; i++)
        fbcon_putc(' ');
    fbcon_colour(fg, BG);
    fbcon_goto((FBCON_COLS - n) / 2, row);
    fbcon_puts(s);
}

// ── menu_core backend ──
void menu_be_screen(void)
{
    fb_clear(BG);
    logo();
    centred(TITLE_ROW, MENU_TITLE, FG);
    centred(HINT_ROW, HINT, FG);
}

int menu_be_rows(void)
{
    return LIST_ROWS_MAX;
}

void menu_be_row(int r, const char *text, int sel)
{
    int y = LIST_Y + r * LIST_ROW_H;
    fb_fill_rect(BAR_X, y, BAR_W, LIST_ROW_H, sel ? HI : BG);
    for (int c = 0; text && text[c]; c++)
        glyph(TEXT_X + c * MENU_FONT_W, y + 1, text[c], sel ? BG : FG, sel ? HI : BG);
}

void menu_be_listed(const char *const *names, int n, int sel)
{
    (void)names;
    (void)n;
    (void)sel;
}

void menu_be_status(const char *text)
{
    centred(COUNT_ROW, text, HI);
}

static uint16_t pad_prev;
static uint32_t menu_t0;

void menu_be_input_start(void)
{
    pad_init();
    pad_prev = ALL_HELD;
    menu_t0 = cpu_cycles();
}

int menu_be_event(void)
{
    pad_poll();
    uint16_t now = pad_state(), seen = pad_take_seen();
    uint16_t down = (now | (seen & ~now)) & ~pad_prev;
    pad_prev = now;
    if (!down)
        return MENU_EV_NONE;
    if (down & PICK)
        return MENU_EV_PICK;
    if (down & PAD_DOWN)
        return MENU_EV_DOWN;
    if (down & PAD_UP)
        return MENU_EV_UP;
    return MENU_EV_OTHER;
}

unsigned menu_be_seconds(void)
{
    return (cpu_cycles() - menu_t0) / CYC_PER_S;
}

_Static_assert(LIST_ROWS_MAX >= 1, "menu: the logo leaves no room for the list (MENU_LOGO_W smaller)");

void menu_show(const char *const *names, int n, int sel)
{
    menu_core_show(names, n, sel);
}

int menu_run(const char *const *names, int n)
{
    unsigned wait_s = return_flag == RETURN_MAGIC ? 0 : MENU_TIMEOUT_S;
    return_flag = 0;
    return menu_core_run(names, n, MENU_DEFAULT < n ? MENU_DEFAULT : 0, wait_s);
}
