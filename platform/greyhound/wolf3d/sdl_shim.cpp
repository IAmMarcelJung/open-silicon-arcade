// sdl_shim.cpp — SDL subset (sdl/SDL.h) on greyhound_v1: surfaces in PSRAM, screen on the
// designer's vga_framebuffer_periph (160x120, 1 byte/px), time from mcycle, entry point.
// Frame path: id_vl/wl_draw blit the whole screenBuffer to `screen`, then SDL_Flip; the blit only
// records the source and the flip samples it straight into the fb (no 64 KB PSRAM copy).
#include <SDL.h>
#undef main
#include <stdio.h>

extern "C" {
#include "greyhound_v1.h"
#include "cpu.h"
#include "fb.h"
#include "fbcon.h"
#include "psram.h"
#if PAD
#include "pad_uart.h"
#include "wolf3d/pad_wolf.h"
#if MENU_EXT
#include "combo_games.h"
#include "fab_cfg.h"
#include "menu.h"
#endif
#endif
#include "loading_pct.h"
#include "wolf3d/wolf_loading.h"
}
#include "fb_view.h"

#ifndef WOLF_PSRAM_MODE
#define WOLF_PSRAM_MODE PSRAM_MODE_QPI
#endif

#define PALETTE_ENTRIES 256U
#define MS_PER_S        1000U
#define CYCLES_PER_MS   (F_CPU / MS_PER_S)
#define VIDEO_BPP       8
#define COL_STEP        2U      // 320 -> 160 columns

// 8-bit channel -> 7 shades: even = solid level, odd = dither of level and level-1 (as Doom's i_video.c).
#define CH_IN_MAX  255U
#define CH_SHADES  (2U * FB_CH_MASK + 1U)
#define CH_ROUND   (CH_IN_MAX / 2U)
#define PAL_SHIFT_R 8U          // 0x0RGB palette entry (fb.h)
#define PAL_SHIFT_G 4U

// HW_PAL (FB_PALETTE pal_en / tag): fb byte = palette index, the map stays identity, colours go to the fabric.
#define HW_PAL (FB_PAL_EN || FB_PAL_TAG)
#define CH_444_MAX 15U

// Palette index -> fb colour; FB_VIEW's renderer maps texels through it (fb_view.h).
extern "C" { uint8_t fbv_palette[PALETTE_ENTRIES] __attribute__((section(".sram_data"))); }
#define palette_map fbv_palette
static SDL_Surface *screen_surf;
static SDL_Surface *pending_src;   // full-surface blit to the screen, shown by the next flip
static SDL_PixelFormat fmt8 = { NULL, VIDEO_BPP, 1 };
static SDL_VideoInfo vinfo = { &fmt8 };
static char no_error[] = "";

// The two screen-size surfaces (screen, screenBuffer) live in named statics, so rvsim's dhist / -W
// see them as objects; other surfaces come from the heap.
#define SCREEN_W 320
#define SCREEN_H 200
#define SCREEN_SURFACES 2
static uint8_t screen_pixels[SCREEN_SURFACES][SCREEN_W * SCREEN_H];
static unsigned screen_pixels_used;

static bool is_screen_pixels(const void *p)
{
    return (const uint8_t *)p >= screen_pixels[0] && (const uint8_t *)p < screen_pixels[SCREEN_SURFACES];
}

static bool is_screen_surface(const SDL_Surface *s) { return is_screen_pixels(s->pixels); }

// FB_VIEW: source rectangle [x0, x1) x [y0, y1) of a screen surface written since the last flip
// (bounding box); flips without it copy nothing.
struct rect { int x0, y0, x1, y1; };
static const rect full_rect = { 0, 0, SCREEN_W, SCREEN_H };
static rect dirty = full_rect;
static void mark_rect(int x, int y, int w, int h)
{
    if (w <= 0 || h <= 0)
        return;
    if (dirty.y0 >= dirty.y1) {
        dirty = { x, y, x + w, y + h };
        return;
    }
    if (x < dirty.x0) dirty.x0 = x;
    if (y < dirty.y0) dirty.y0 = y;
    if (x + w > dirty.x1) dirty.x1 = x + w;
    if (y + h > dirty.y1) dirty.y1 = y + h;
}
static void mark_all(void) { mark_rect(0, 0, SCREEN_W, SCREEN_H); }
static void dirty_clear(void) { dirty = { 0, 0, 0, 0 }; }
#if FB_VIEW
int fbv_w, fbv_h;
static int fbv_x0, fbv_y0;
static bool view_in_fb;      // set by the 3D refresh for the next flip
static bool last_flip_3d;    // the fb view area shows a rendered 3D frame
static const SDL_Surface *shown_src;

void fbv_mark_dirty(const void *pixels)
{
    if (is_screen_pixels(pixels))
        mark_all();
}

void fbv_mark_rect(const void *pixels, int x, int y, int w, int h)
{
    if (is_screen_pixels(pixels))
        mark_rect(x, y, w, h);
}

// fb row r shows source row r * SRC_H / DST_H: first fb row at or below source row y.
static int fb_row_at(int y) { return (y * FBV_DST_H + FBV_SRC_H - 1) / FBV_SRC_H; }

void fbv_set_view(int x, int y, int w, int h)
{
    fbv_x0 = x / FBV_COL_STEP;
    fbv_w = w / FBV_COL_STEP;
    fbv_y0 = fb_row_at(y);
    fbv_h = fb_row_at(y + h) - fbv_y0;
}

#if FBV_MODE != FBV_BUFFER
// The renderer writes the shown fb (FBV_DIRECT: as drawn, flickers; FBV_STRIPS: composed strips).
uint8_t *fbv_view_base(void)
{
    return (uint8_t *)fb_mem() + fbv_y0 * FB_WIDTH + fbv_x0;
}

void fbv_view_drawn(void) { view_in_fb = true; }
#else
// fb-size back buffer (PSRAM): the view is drawn there, then copied to the fb in one pass.
static uint32_t view_buf[FB_SIZE / sizeof(uint32_t)];

uint8_t *fbv_view_base(void)
{
    return (uint8_t *)view_buf + fbv_y0 * FB_WIDTH + fbv_x0;
}

void fbv_view_drawn(void)
{
    const unsigned words = (unsigned)fbv_w / sizeof(uint32_t);
    const unsigned first = ((unsigned)fbv_y0 * FB_WIDTH + (unsigned)fbv_x0) / sizeof(uint32_t);
    volatile uint32_t *fb = (volatile uint32_t *)fb_mem() + first;
    const uint32_t *src = view_buf + first;
    for (int y = 0; y < fbv_h; y++, fb += FB_WIDTH / sizeof(uint32_t), src += FB_WIDTH / sizeof(uint32_t))
        for (unsigned i = 0; i < words; i++)
            fb[i] = src[i];
    view_in_fb = true;
}
#endif
#endif

size_t SDL_strlcpy(char *dst, const char *src, size_t n)
{
    size_t len = strlen(src);
    if (n) {
        size_t c = len < n - 1 ? len : n - 1;
        memcpy(dst, src, c);
        dst[c] = 0;
    }
    return len;
}

size_t SDL_strlcat(char *dst, const char *src, size_t n)
{
    size_t d = strnlen(dst, n);
    return d == n ? n + strlen(src) : d + SDL_strlcpy(dst + d, src, n - d);
}

int SDL_Init(Uint32 flags) { (void)flags; return 0; }
void SDL_Quit(void) {}
char *SDL_GetError(void) { return no_error; }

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

Uint32 SDL_GetTicks(void)
{
    return (Uint32)(cycles64() / CYCLES_PER_MS);
}

void SDL_Delay(Uint32 ms)
{
    uint64_t end = cycles64() + (uint64_t)ms * CYCLES_PER_MS;
    while (cycles64() < end)
        ;
}

const SDL_VideoInfo *SDL_GetVideoInfo(void) { return &vinfo; }

SDL_Surface *SDL_CreateRGBSurface(Uint32 flags, int w, int h, int bpp, Uint32 rm, Uint32 gm, Uint32 bm, Uint32 am)
{
    (void)rm; (void)gm; (void)bm; (void)am;
    if (bpp != VIDEO_BPP)
        return NULL;
    SDL_Surface *s = (SDL_Surface *)malloc(sizeof(SDL_Surface));
    if (!s)
        return NULL;
    s->flags = flags;
    s->format = &fmt8;
    s->w = w;
    s->h = h;
    s->pitch = (Uint16)w;
    if (w == SCREEN_W && h == SCREEN_H && screen_pixels_used < SCREEN_SURFACES)
        s->pixels = screen_pixels[screen_pixels_used++];
    else
        s->pixels = calloc((size_t)w * (size_t)h, 1);
    if (!s->pixels) {
        free(s);
        return NULL;
    }
    return s;
}

void SDL_FreeSurface(SDL_Surface *s)
{
    if (!s)
        return;
    if (pending_src == s)
        pending_src = NULL;
    if (!is_screen_surface(s))
        free(s->pixels);
    free(s);
}

SDL_Surface *SDL_SetVideoMode(int w, int h, int bpp, Uint32 flags)
{
    screen_surf = SDL_CreateRGBSurface(flags & ~SDL_DOUBLEBUF, w, h, bpp, 0, 0, 0, 0);
    return screen_surf;
}

static unsigned shade(uint8_t v) { return (v * (CH_SHADES - 1U) + CH_ROUND) / CH_IN_MAX; }
static unsigned level(unsigned s) { return (s + 1U) / 2U; }
#define BYTE_BITS   8U
#define PX_PER_WORD 4U
#define BYTE_MASK   0xFFU
#define HALF_BITS   16U

// Sample src (320x200) into the fb: every COL_STEP-th column, row y*h/FB_HEIGHT. skip_view keeps
// the FB_VIEW rectangle (already rendered there). Only source rectangle r (whole fb words).
static void present(const SDL_Surface *src, bool skip_view, const rect &r)
{
    const unsigned src_word = COL_STEP * PX_PER_WORD;     // source columns per fb word
    const unsigned fx0 = (unsigned)r.x0 / src_word * PX_PER_WORD;
    const unsigned fx1 = ((unsigned)r.x1 + src_word - 1) / src_word * PX_PER_WORD;
    volatile uint32_t *dst = (volatile uint32_t *)fb_mem();
    for (unsigned y = 0; y < FB_HEIGHT; y++, dst += FB_WIDTH / PX_PER_WORD) {
        int sy = (int)(y * (unsigned)src->h / FB_HEIGHT);
        if (sy < r.y0 || sy >= r.y1)
            continue;
        const uint8_t *row = (const uint8_t *)src->pixels + sy * src->pitch;
#if FB_VIEW
        if (skip_view && (int)y >= fbv_y0 && (int)y < fbv_y0 + fbv_h) {
            volatile uint8_t *d = (volatile uint8_t *)dst;
            for (int x = (int)fx0; x < (int)fx1; x++) {
                if (x == fbv_x0)
                    x += fbv_w;
                if (x < (int)fx1)
                    d[x] = palette_map[row[x * COL_STEP]];
            }
            continue;
        }
#else
        (void)skip_view;
#endif
        // Word loads (pitch and pixels word aligned): bytes 0 and 2 of each source word.
        volatile uint32_t *d = dst + fx0 / PX_PER_WORD;
        const uint32_t *w = (const uint32_t *)(row + fx0 * COL_STEP);
        for (unsigned x = fx0; x < fx1; x += PX_PER_WORD, w += 2) {
            uint32_t a = w[0], b = w[1];
            *d++ = palette_map[a & BYTE_MASK] | ((uint32_t)palette_map[(a >> HALF_BITS) & BYTE_MASK] << BYTE_BITS) |
                   ((uint32_t)palette_map[b & BYTE_MASK] << (2U * BYTE_BITS)) |
                   ((uint32_t)palette_map[(b >> HALF_BITS) & BYTE_MASK] << (3U * BYTE_BITS));
        }
    }
}

static unsigned solid(unsigned s) { return !(s & 1U); }
static unsigned blue_level(uint8_t v) { return (v * FB_CH_MASK + CH_ROUND) / CH_IN_MAX; }

// Greys use only levels where r, g, b agree (no dither), so they stay neutral (as Doom's i_video.c).
static uint8_t fb_colour(const SDL_Color *c)
{
    if (c->r == c->g && c->g == c->b) {
        unsigned v = blue_level(c->b);
        return FB_RGB(v, v, v);
    }
    unsigned r = shade(c->r);
    unsigned g = shade(c->g);
    return (uint8_t)((solid(r) << FB_RED_LSB_SHIFT) | (solid(g) << FB_GREEN_LSB_SHIFT) |
                     (level(r) << FB_RED_SHIFT) | (level(g) << FB_GREEN_SHIFT) |
                     (blue_level(c->b) << FB_BLUE_SHIFT));
}

#if HW_PAL
static uint32_t ch444(uint8_t v) { return (v * CH_444_MAX + CH_ROUND) / CH_IN_MAX; }
#endif

int SDL_SetPalette(SDL_Surface *s, int flags, SDL_Color *colors, int first, int n)
{
    if (s != screen_surf || !(flags & SDL_PHYSPAL))
        return 1;
#if HW_PAL
    // pixels unchanged: fades need no redraw. PAL_EN only once all entries are written (pal_en).
    for (int i = 0; i < n; i++) {
        const SDL_Color *c = &colors[i];
        fb_palette_set((unsigned)(first + i), ch444(c->r) << PAL_SHIFT_R | ch444(c->g) << PAL_SHIFT_G | ch444(c->b));
    }
    if (first == 0 && n >= (int)PALETTE_ENTRIES)
        fb_palette_enable(true);
    return 1;
#endif
    for (int i = 0; i < n; i++)
        palette_map[first + i] = fb_colour(&colors[i]);
#if FB_VIEW
    // Fades: re-present a still screen now (no flip follows); a 3D frame repaints with the next one.
    mark_all();
    if (shown_src && !last_flip_3d) {
        present(shown_src, false, full_rect);
        dirty_clear();
    }
#endif
    return 1;
}

int SDL_SetColors(SDL_Surface *s, SDL_Color *colors, int first, int n)
{
    return SDL_SetPalette(s, SDL_LOGPAL | SDL_PHYSPAL, colors, first, n);
}

Uint32 SDL_MapRGB(const SDL_PixelFormat *f, Uint8 r, Uint8 g, Uint8 b)
{
    (void)f; (void)r; (void)g; (void)b;
    return 0;
}

int SDL_BlitSurface(SDL_Surface *src, SDL_Rect *srcrect, SDL_Surface *dst, SDL_Rect *dstrect)
{
    if (dst == screen_surf && !srcrect && !dstrect && src->w == dst->w && src->h == dst->h) {
        pending_src = src;   // shown by the next flip; no pixel copy
        return 0;
    }
    int sx = srcrect ? srcrect->x : 0, sy = srcrect ? srcrect->y : 0;
    int w = srcrect ? srcrect->w : src->w, h = srcrect ? srcrect->h : src->h;
    int dx = dstrect ? dstrect->x : 0, dy = dstrect ? dstrect->y : 0;
    if (dx < 0) { sx -= dx; w += dx; dx = 0; }
    if (dy < 0) { sy -= dy; h += dy; dy = 0; }
    if (dx + w > dst->w) w = dst->w - dx;
    if (dy + h > dst->h) h = dst->h - dy;
    if (sx + w > src->w) w = src->w - sx;
    if (sy + h > src->h) h = src->h - sy;
    if (is_screen_surface(dst))
        mark_rect(dx, dy, w, h);
    if (dstrect) {
        dstrect->w = (Uint16)(w > 0 ? w : 0);
        dstrect->h = (Uint16)(h > 0 ? h : 0);
    }
    for (int y = 0; y < h; y++)
        memcpy((uint8_t *)dst->pixels + (dy + y) * dst->pitch + dx,
               (const uint8_t *)src->pixels + (sy + y) * src->pitch + sx, (size_t)w);
    return 0;
}

int SDL_FillRect(SDL_Surface *s, SDL_Rect *r, Uint32 colour)
{
    int x = r ? r->x : 0, y = r ? r->y : 0;
    int w = r ? r->w : s->w, h = r ? r->h : s->h;
    if (is_screen_surface(s))
        mark_rect(x, y, w, h);
    for (int row = y; row < y + h && row < s->h; row++)
        memset((uint8_t *)s->pixels + row * s->pitch + x, (int)colour, (size_t)w);
    return 0;
}

#define ACK_KEY SDLK_SPACE
static bool ack_release_pending;

static void key_event(SDL_Event *e, Uint8 type)
{
    memset(e, 0, sizeof(*e));
    e->type = type;
    e->key.type = type;
    e->key.keysym.sym = ACK_KEY;
}

#if PAD
// PAD=1: SNES pad (common/PAD_UART.md) -> key events. No pad (timed out / never seen) = the old auto-ack
// behaviour, so attract demo and fps runs are unchanged; any button during the demo aborts it (original).
#define PAD_QUEUE    32U    // power of two
#define PAD_WEAPON_SYM SDLK_END   // Select (pad_wolf.h) release without L/R: next weapon; Select is handled apart
#define PAD_VOL_KEYS (PAD_L | PAD_R)
static struct { SDLKey sym; Uint8 type; } pad_q[PAD_QUEUE];
static unsigned pad_q_head, pad_q_tail;
static uint16_t pad_prev, pad_raw_prev;   // game mask / pad mask of the last update
static bool pad_ready, sel_used;
extern "C" int sd_sfx_vol_step(int delta);   // sd_i2s.cpp / sd_null.cpp

static void pad_queue(SDLKey sym, Uint8 type);

static void pad_push(uint16_t bits, Uint8 type)
{
    for (unsigned i = 0; i < PAD_BUTTONS; i++) {   // common/wolf3d/pad_wolf.h, shared with DI-OWAS
        if (!(bits & 1u << i))
            continue;
        for (unsigned k = 0; k < PAD_WOLF_SYMS && pad_wolf_syms[i][k] != SDLK_UNKNOWN; k++)
            pad_queue(pad_wolf_syms[i][k], type);
    }
}

static void pad_queue(SDLKey sym, Uint8 type)
{
    if (pad_q_tail - pad_q_head == PAD_QUEUE)
        return;
    pad_q[pad_q_tail % PAD_QUEUE].sym = sym;
    pad_q[pad_q_tail % PAD_QUEUE].type = type;
    pad_q_tail++;
}

static void pad_push_sym(SDLKey sym)    // tap: down + up
{
    pad_queue(sym, SDL_KEYDOWN);
    pad_queue(sym, SDL_KEYUP);
}

// Fills the queue from the pad: releases first, then presses, then taps (down + up) shorter than a poll gap.
static void pad_update(void)
{
    if (!pad_ready) {
        pad_init();
        pad_ready = true;
    }
    pad_poll();
    uint16_t raw = pad_state();
    uint16_t seen = pad_take_seen();
    // Select held: L = quieter, R = louder (press edges, not passed to the game, not saved). Select release
    // = next weapon tap, only if no L/R came in between (same rule as Doom's automap).
    bool sel = (raw | pad_raw_prev) & PAD_SELECT;
    if (sel) {
        uint16_t lr = (raw | seen) & ~pad_raw_prev & PAD_VOL_KEYS;
        if (lr & PAD_L) sd_sfx_vol_step(-1);
        if (lr & PAD_R) sd_sfx_vol_step(1);
        if (lr)
            sel_used = true;
    }
    uint16_t m = raw & ~PAD_SELECT & ~((raw & PAD_SELECT) ? PAD_VOL_KEYS : 0);
    uint16_t taps = seen & ~raw & ~pad_raw_prev & ~PAD_SELECT & ~(sel ? PAD_VOL_KEYS : 0) & ~m & ~pad_prev;
    pad_push(pad_prev & ~m, SDL_KEYUP);
    pad_push(m & ~pad_prev, SDL_KEYDOWN);
    pad_push(taps, SDL_KEYDOWN);
    pad_push(taps, SDL_KEYUP);
    bool sel_tap = (seen & PAD_SELECT) && !((raw | pad_raw_prev) & PAD_SELECT);   // shorter than a poll gap
    if (((pad_raw_prev & PAD_SELECT) && !(raw & PAD_SELECT)) || sel_tap) {
        if (!sel_used)
            pad_push_sym(PAD_WEAPON_SYM);
        sel_used = false;
    }
    pad_prev = m;
    pad_raw_prev = raw;
}

static bool pad_pop(SDL_Event *e)
{
    if (pad_q_head == pad_q_tail)
        return false;
    if (e) {
        key_event(e, pad_q[pad_q_head % PAD_QUEUE].type);
        e->key.keysym.sym = pad_q[pad_q_head % PAD_QUEUE].sym;
    }
    pad_q_head++;
    return true;
}
#endif

int SDL_WaitEvent(SDL_Event *e)
{
#if PAD
    for (;;) {
        if (pad_pop(e))
            return 1;
        pad_update();
        if (pad_timed_out() && pad_q_head == pad_q_tail)
            break;      // no pad: auto-ack below
    }
#endif
    key_event(e, SDL_KEYDOWN);
    ack_release_pending = true;
    return 1;
}

int SDL_PollEvent(SDL_Event *e)
{
#if PAD
    if (pad_pop(e))
        return 1;
#endif
#if PAD
    if (!ack_release_pending) {
        pad_update();
        return pad_pop(e);
    }
#else
    if (!ack_release_pending)
        return 0;
#endif
    ack_release_pending = false;
    if (e)
        key_event(e, SDL_KEYUP);
    return 1;
}

// FRAME_MARK=1: one write per frame to the fabric FRAME_MARK register (rvsim -M logs its cycle;
// on silicon only with a bitstream that has it, the designer fb does not).
#ifndef FRAME_MARK
#define FRAME_MARK 0
#endif
#define FRAME_MARK_REG (FABRIC_BASE + 0x400004UL)

// rvsim frame marker (-m): one call per shown frame.
extern "C" __attribute__((noinline)) void frame_mark(void)
{
#if FRAME_MARK
    *(volatile uint32_t *)FRAME_MARK_REG = 1;
#endif
    __asm__ volatile("");
}

#if MENU_EXT
static const char *const menu_games[] = COMBO_GAMES;
#define MENU_GAMES ((int)(sizeof menu_games / sizeof menu_games[0]))
#endif

// Loading progress: common/wolf3d/wolf_loading.cpp with this platform's table (loading_pct.h, measured in rvsim) and
// hooks: the combo's menu loading screen until the sign-on's first flip, FRAME_MARK strobes in profile builds.
#define LOADING_INIT_LINES 3       // events from console text before the first one there (combo: main's
                                   // "GREYHOUND WOLF3D" + fab_cfg_report lines, counted by the menu)
#if LOADING_PROFILE
// rvsim -M: one FRAME_MARK strobe at the loading start and per event (the menu strobes those before the sign-on),
// then per frame from the sign-on's last one; ../doom/tools/loading_table.py -> loading_pct.h
static bool signon_marks;

static void mark_strobe(void)
{
    *(volatile uint32_t *)FRAME_MARK_REG = 1;
}

extern "C" void menu_loading_event(int idx)
{
    (void)idx;
    mark_strobe();
}

extern "C" void wolf_loading_mark(int idx)
{
    (void)idx;
    if (signon_marks)
        mark_strobe();
}

extern "C" void wolf_loading_done(unsigned events)
{
    printf("LOADING EVENTS %u\n", events);   // ../doom/tools/loading_table.py
}
#endif

#if MENU_EXT
extern "C" void wolf_loading_menu_step(unsigned pct)
{
    (void)pct;                     // the menu counts its own events (console lines too) on the same table
    menu_loading_step();
}

extern "C" void wolf_loading_signon_up(void)
{
    menu_loading_stop();           // console text on the screen again (I_Error / trap reports)
#if LOADING_PROFILE
    signon_marks = true;
#endif
}
#endif

int SDL_Flip(SDL_Surface *s)
{
#if LOADING_PROFILE
    if (wolf_loading_flip() == WOLF_FLIP_FRAME)   // the profile's marks: events only until the loading ends
        frame_mark();
#else
    wolf_loading_flip();
    frame_mark();
#endif
    const SDL_Surface *src = pending_src ? pending_src : s;
    pending_src = NULL;
#if FB_VIEW
    last_flip_3d = view_in_fb;
    view_in_fb = false;
    if (src != shown_src)
        present(src, last_flip_3d, full_rect);
    else if (dirty.y0 < dirty.y1)
        present(src, last_flip_3d, dirty);
    shown_src = src;
#else
    present(src, false, full_rect);
#endif
    dirty_clear();
    return 0;
}

// Non-ecall exceptions (start.S): show cause/pc/tval, then wfi.
extern "C" void trap_report(uint32_t cause, uint32_t epc, uint32_t tval)
{
#if HW_PAL
    fb_palette_console();
#endif
    fbcon_goto(0, 0);
    fbcon_colour(FB_RED, FB_BLACK);
    fbcon_printf("TRAP C%lX PC%08lX\nTVAL %08lX\n", (unsigned long)cause, (unsigned long)epc,
                 (unsigned long)tval);
    cpu_sleep_forever();
}

// No $HOME: config + saves in "/" (libc_backend.c: read-only, so the defaults are used).
static char arg0[] = "wolf3d";
static char arg_configdir[] = "--configdir";
static char arg_root[] = "/";
// 320x200: the original resolution (default 640x400); the fb shows every 2nd column, 120 of 200 rows.
static char arg_res[] = "--res";
static char arg_w[] = "320";
static char arg_h[] = "200";
static char *wolf_argv[] = { arg0, arg_configdir, arg_root, arg_res, arg_w, arg_h, NULL };
#define WOLF_ARGC 6

int main(void)
{
    psram_set_mode(WOLF_PSRAM_MODE);
    fb_init();
#if HW_PAL
    for (unsigned i = 0; i < PALETTE_ENTRIES; i++)
        palette_map[i] = (uint8_t)i;
#endif
#if MENU_EXT
    bool kept = fab_cfg_kept();    // the selector's menu is still on the screen
    if (!kept && !fb_selftest())
        cpu_sleep_forever();
    fbcon_init();
    if (!kept)
        menu_show(menu_games, MENU_GAMES, COMBO_WOLF);
    menu_loading_start(menu_games[COMBO_WOLF], wolf_loading_pct, WOLF_LOADING_EVENTS);
#else
    if (!fb_selftest())
        cpu_sleep_forever();
    fb_clear(FB_BLACK);
    fbcon_init();
#endif
    wolf_loading_start(wolf_loading_pct, WOLF_LOADING_EVENTS, LOADING_INIT_LINES);
    fbcon_colour(FB_CYAN, FB_BLACK);
    printf("GREYHOUND WOLF3D\n");
    fbcon_colour(FB_WHITE, FB_BLACK);
#if MENU_EXT
    fab_cfg_report();              // UART only (loading screen): S = the selector's fabric kept
#endif
    return SDL_main(WOLF_ARGC, wolf_argv);
}
