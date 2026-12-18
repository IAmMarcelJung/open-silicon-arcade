// SPDX-License-Identifier: Apache-2.0
// sdl_shim.cpp - SDL 1.2 subset (sdl/SDL.h) on DI-OWAS: surfaces in the octal PSRAM, screen on the eFPGA
// vga_soft scan-out (320x200, 8-bit palette index -> RGB222), time from mcycle, input from wolf_input.cpp,
// entry point. Structure and blit/flip scheme from the Greyhound port's sdl_shim.cpp.
//
// Frame path: id_vl/wl_draw blit the whole screenBuffer to `screen`, then SDL_Flip. The blit only records the
// source; the flip copies that 320x200 frame with the crypto DMA (bypass mode) into the display buffer, so the
// scan-out never shows a half-drawn frame. The palette is a 256-byte RGB222 table that vga_soft reloads every
// vertical blanking, so palette fades need no redraw. Without the vga_soft ID (owsim, other fabric configuration)
// the display stays off.
#include <SDL.h>
#undef main
#include <stdio.h>

#include "owas_wolf.h"
#include "../gamemenu/menu_progress.h"
#include "wolf_input.h"
#include "loading_pct.h"
#include "wolf3d/wolf_loading.h"

#define PALETTE_ENTRIES 256U
#define MS_PER_S        1000U
#define CYCLES_PER_MS   (F_CPU / MS_PER_S)
#define VIDEO_BPP       8
#define SCREEN_W        320
#define SCREEN_H        200
#define SCREEN_SURFACES 2
#define FRAME_BYTES     (SCREEN_W * SCREEN_H)
#define DMA_BLOCK       16U
#define VGA_ALIGN       64U     // DMA and scan-out read in 64 B bursts

static SDL_Surface *screen_surf;
static SDL_Surface *pending_src;   // full-surface blit to the screen, shown by the next flip
static SDL_PixelFormat fmt8 = { NULL, VIDEO_BPP, 1 };
static SDL_VideoInfo vinfo = { &fmt8 };
static char no_error[] = "";

// The two screen-size surfaces (screen, screenBuffer) are named statics (owsim -H sees them as objects).
static uint8_t screen_pixels[SCREEN_SURFACES][FRAME_BYTES] __attribute__((aligned(VGA_ALIGN)));
static unsigned screen_pixels_used;

// owsim -D frame dumps: "gametic" = shown frame number, written after "screens" points at the shown frame
extern "C" {
__attribute__((used)) volatile uint32_t gametic;
__attribute__((used)) uint8_t *volatile screens[1];
}

static bool is_screen_surface(const SDL_Surface *s)
{
    const uint8_t *p = (const uint8_t *)s->pixels;
    return p >= screen_pixels[0] && p < screen_pixels[SCREEN_SURFACES];
}

// ---------------------------------------------------------------- vga_soft display
#if WOLF_VGA
static bool vga_on;
static uint8_t vga_frame[FRAME_BYTES] __attribute__((aligned(VGA_ALIGN)));          // display buffer
static volatile uint8_t vga_pal[PALETTE_ENTRIES] __attribute__((aligned(VGA_ALIGN)));   // RGB222 entries

static void vga_init(void)
{
    menu_progress(100);   // game menu: start-up bar full right before Wolf3D takes over the screen
    // couple the slot first: after reset it is decoupled (SLOT_CTRL[1:0] = 11) and a fabric access faults
    MGR_SLOT0_CTRL = SLOT_CTRL_PMOD_EN;
    uint32_t id = VGA_ID;
    if (id != VGA_ID_VALUE) {
        printf("VGA: no vga_soft (ID 0x%08lx), display off\n", (unsigned long)id);
        MGR_SLOT0_CTRL = SLOT_CTRL_DECOUPLE;
        return;
    }
    memset(vga_frame, 0, sizeof vga_frame);
    for (unsigned i = 0; i < PALETTE_ENTRIES; i++)
        vga_pal[i] = 0;
    VGA_FRAME_BASE = (uint32_t)vga_frame;
    VGA_PAL_BASE = (uint32_t)vga_pal;
    VGA_CTRL = 1U;
    vga_on = true;
    printf("VGA: on, frame 0x%08lx palette 0x%08lx\n", (unsigned long)(uint32_t)vga_frame,
           (unsigned long)(uint32_t)vga_pal);
}

// copy one 320x200 frame into the display buffer (~3 ms); wait, the game draws the next frame into src
static void vga_copy_frame(const uint8_t *src)
{
    CRYPTO_CTRL = CRYPTO_CTRL_BYPASS;
    CRYPTO_SRC_ADDR = (uint32_t)src;
    CRYPTO_DST_ADDR = (uint32_t)vga_frame;
    CRYPTO_DMA_BLOCKS = FRAME_BYTES / DMA_BLOCK;
    CRYPTO_GO = 1U;
    for (uint32_t polls = 0; polls < DMA_POLL_LIMIT; polls++) {
        uint32_t st = CRYPTO_DMA_STATUS;
        if (st & DMA_ST_ERROR) {
            printf("VGA: DMA error 0x%lx, display off\n", (unsigned long)st);
            vga_on = false;
            return;
        }
        if (st & DMA_ST_DONE)
            return;
    }
    printf("VGA: DMA timeout, display off\n");
    vga_on = false;
}

// 0..255 -> 0..3, rounded
static inline uint32_t to2(uint32_t v) { return (v * 3U + 127U) / 255U; }
#endif

// ---------------------------------------------------------------- FB_VIEW=1 strip renderer (fb.h, fb_view.h)
#if FB_VIEW
// The fb is screenBuffer (320x200, same coordinates): the view rectangle maps 1:1, nothing else to do.
extern SDL_Surface *screenBuffer;
int fbv_w, fbv_h;
static int fbv_x0, fbv_y0;

void fbv_set_view(int x, int y, int w, int h)
{
    fbv_x0 = x;
    fbv_y0 = y;
    fbv_w = w;
    fbv_h = h;
}

uint8_t *fbv_view_base(void)
{
    return (uint8_t *)screenBuffer->pixels + fbv_y0 * screenBuffer->pitch + fbv_x0;
}

void fbv_view_drawn(void) {}
void fbv_mark_dirty(const void *pixels) { (void)pixels; }
void fbv_mark_rect(const void *pixels, int x, int y, int w, int h) { (void)pixels; (void)x; (void)y; (void)w; (void)h; }
#endif

// ---------------------------------------------------------------- SDL basics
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

Uint32 SDL_GetTicks(void)
{
    return (Uint32)(cpu_cycles() / CYCLES_PER_MS);
}

void SDL_Delay(Uint32 ms)
{
    uint64_t end = cpu_cycles() + (uint64_t)ms * CYCLES_PER_MS;
    while (cpu_cycles() < end)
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

int SDL_SetPalette(SDL_Surface *s, int flags, SDL_Color *colors, int first, int n)
{
    if (s != screen_surf || !(flags & SDL_PHYSPAL))
        return 1;
#if WOLF_VGA
    // RGB222 = R1 R0 G1 G0 B1 B0; the scan-out reloads the table every vertical blanking
    if (vga_on)
        for (int i = 0; i < n; i++) {
            const SDL_Color *c = &colors[i];
            vga_pal[first + i] = (uint8_t)((to2(c->r) << 4) | (to2(c->g) << 2) | to2(c->b));
        }
#else
    (void)colors; (void)first; (void)n;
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
    for (int row = y; row < y + h && row < s->h; row++)
        memset((uint8_t *)s->pixels + row * s->pitch + x, (int)colour, (size_t)w);
    return 0;
}

// ---------------------------------------------------------------- events
// WOLF_INPUT=0 (or nothing received yet): a blocking wait (SDL_WaitEvent, only IN_Ack uses it) gets a space
// press at once, the release follows on the next poll; the attract loop runs by itself.
static bool ack_release_pending;

static void key_event(SDL_Event *e, Uint8 type, SDLKey sym)
{
    memset(e, 0, sizeof(*e));
    e->type = type;
    e->key.type = type;
    e->key.keysym.sym = sym;
}

int SDL_PollEvent(SDL_Event *e)
{
    if (ack_release_pending) {
        ack_release_pending = false;
        if (e)
            key_event(e, SDL_KEYUP, SDLK_SPACE);
        return 1;
    }
#if WOLF_INPUT
    SDLKey sym;
    bool down;
    if (wi_poll(&sym, &down)) {
        if (e)
            key_event(e, down ? SDL_KEYDOWN : SDL_KEYUP, sym);
        return 1;
    }
#endif
    return 0;
}

int SDL_WaitEvent(SDL_Event *e)
{
#if WOLF_INPUT
    if (wi_active())
        for (;;)
            if (SDL_PollEvent(e))
                return 1;
#endif
    key_event(e, SDL_KEYDOWN, SDLK_SPACE);
    ack_release_pending = true;
    return 1;
}

// ---------------------------------------------------------------- frame
#if FRAME_LOG
static uint64_t ft_last, ft_uart;
static uint32_t ft_frames;
#endif

// Loading progress (common/wolf3d/wolf_loading.cpp, table loading_pct.h measured in owsim): the sign-on's logo grid
// fills gold while the init runs. LOADING_PROFILE: the cycle of the loading start, of every event and of the
// sign-on's last picture, printed at the end ("LE" lines, ../../greyhound/doom/tools/loading_table.py -).
#if LOADING_PROFILE
#define LOADING_MARKS_MAX 512
static uint32_t loading_marks[LOADING_MARKS_MAX];
static unsigned loading_marks_n;

static void loading_mark_now(void)
{
    if (loading_marks_n < LOADING_MARKS_MAX)
        loading_marks[loading_marks_n++] = (uint32_t)cpu_cycles();
}

extern "C" void wolf_loading_mark(int idx)
{
    (void)idx;
    loading_mark_now();
}

extern "C" void wolf_loading_done(unsigned events)
{
    loading_mark_now();
    for (unsigned i = 0; i < loading_marks_n; i++)
        printf("LE %lu\n", (unsigned long)loading_marks[i]);
    printf("LOADING EVENTS %u\n", events);
}
#endif

int SDL_Flip(SDL_Surface *s)
{
    int loading_flip = wolf_loading_flip();
    const SDL_Surface *src = pending_src ? pending_src : s;
    pending_src = NULL;
#if WOLF_VGA
    if (vga_on)
        vga_copy_frame((const uint8_t *)src->pixels);
#endif
    if (loading_flip == WOLF_FLIP_PROGRESS)
        return 0;                  // a sign-on fill step, not a game frame: no frame count, CRC or timing line
    screens[0] = (uint8_t *)src->pixels;
    gametic++;
#if FRAME_CRC
    if ((gametic % FRAME_CRC) == 0)
        printf("FC %lu %08lx\n", (unsigned long)gametic,
               (unsigned long)crc32_buf((const uint8_t *)src->pixels, FRAME_BYTES));
#endif
#if FRAME_LOG
    // FT = frames and cycles since the last FT line (its own UART time excluded)
    ft_frames++;
    if ((gametic % FRAME_LOG) == 0) {
        uint64_t t0 = cpu_cycles();
        printf("FT %lu %lu %lu\n", (unsigned long)gametic, (unsigned long)ft_frames,
               (unsigned long)(t0 - ft_last - ft_uart));   // nano printf: no %llu; < 85 s per line
        uint64_t t1 = cpu_cycles();
        ft_uart = t1 - t0;
        ft_last = t0;
        ft_frames = 0;
    }
#endif
    return 0;
}

// Exceptions (start.S): report and stop
extern "C" void trap_report(uint32_t cause, uint32_t epc, uint32_t tval)
{
    printf("\nTRAP mcause 0x%08lx mepc 0x%08lx mtval 0x%08lx\n", (unsigned long)cause, (unsigned long)epc,
           (unsigned long)tval);
    for (;;)
        ;
}

// No $HOME: config + saves in "/" (libc_backend.c: read-only, so the defaults are used). 320x200 = original.
static char arg0[] = "wolf3d";
static char arg_configdir[] = "--configdir";
static char arg_root[] = "/";
static char arg_res[] = "--res";
static char arg_w[] = "320";
static char arg_h[] = "200";
static char *wolf_argv[] = { arg0, arg_configdir, arg_root, arg_res, arg_w, arg_h, NULL };
#define WOLF_ARGC 6

int main(void)
{
    printf("\nDI-OWAS Wolfenstein 3D (Wolf4SDL, shareware data)\n");
    wolf_loading_start(wolf_loading_pct, WOLF_LOADING_EVENTS, 0);
#if WOLF_VGA
    vga_init();
#endif
#if WOLF_INPUT
    wi_init();
#endif
    return SDL_main(WOLF_ARGC, wolf_argv);
}
