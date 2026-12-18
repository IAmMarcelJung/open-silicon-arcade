// fb_screen.c — FB_RENDER support: destination switch, fb drawing of patches / rect copies / border erases, the
// wipe hooks (the melt runs on screens[] in PSRAM, as in stock; the fb gets screens[0] copied each frame).
// V_DrawPatch / V_DrawPatchDirect / V_CopyRect / wipe_StartScreen / wipe_ScreenWipe are renamed in the generated
// copies of v_video.c and f_wipe.c (tools/src_rename.py, ...Ram) and wrapped here.
#include "fb_screen.h"

#if FB_RENDER
#include <string.h>

#include "doomstat.h"
#include "d_player.h"
#include "i_video.h"
#include "m_swap.h"
#include "r_data.h"
#include "r_main.h"
#include "v_video.h"
#include "w_wad.h"

#define NO_ROW      (-1)
#define PIXEL_SKIP  1U   // low detail shows every 2nd column
#define POST_END    0xFF

int fb_view __attribute__((section(".sram_data")));

static gamestate_t last_gs = (gamestate_t)-1;   // gamestate of the last frame shown
static int wipe_run;        // a wipe is on screen: everything draws into screens[] and is copied
static int wipe_done;       // last wipe step returned: the final frame is still copied
static int level_in_ram;    // the last frame shown was a level frame drawn into screens[0]
static signed char row_of[SCREENHEIGHT];
static int row_of_ready;

extern int wipe_StartScreenRam(int x, int y, int width, int height);
extern int wipe_ScreenWipeRam(int wipeno, int x, int y, int width, int height, int ticks);
extern void V_DrawPatchRam(int x, int y, int scrn, patch_t *patch);
extern void V_DrawPatchDirectRam(int x, int y, int scrn, patch_t *patch);
extern void V_CopyRectRam(int srcx, int srcy, int srcscrn, int width, int height, int destx, int desty, int destscrn);

static void init_rows(void)
{
    for (int r = 0; r < SCREENHEIGHT; r++)
        row_of[r] = R_RowDrawn(r) ? (signed char)(FB_VIEW_Y0 + DRAWN_BEFORE(r)) : NO_ROW;
    row_of_ready = 1;
}

int FB_RowOf(int r)
{
    if (!row_of_ready)
        init_rows();
    return row_of[r];
}

int FB_Direct(void)
{
#ifdef FB_FORCE_RAM
    return 0;
#endif
    return gamestate == GS_LEVEL && last_gs == GS_LEVEL && !automapactive && !menuactive && !wipe_run &&
           players[displayplayer].playerstate != PST_DEAD;
}

// Menu open, automap, a dead player (a restart wipe follows) or a wipe: the frame is drawn into screens[0]
// so that a wipe finds the start picture there.
int FB_FrameShown(void)
{
    int copy = !FB_Direct();
    level_in_ram = copy && gamestate == GS_LEVEL;
    last_gs = gamestate;
    if (wipe_done) {
        wipe_done = 0;
        wipe_run = 0;
    }
    return copy;
}

// screens[0] bytes [ofs, ofs + count) (320 wide rows, shown pixels only) from src[0..count).
void FB_BlitRange(const uint8_t *src, unsigned ofs, int count)
{
    unsigned x = ofs % SCREENWIDTH, y = ofs / SCREENWIDTH;
    while (count > 0) {
        unsigned n = SCREENWIDTH - x;   // bytes left in this row
        if ((int)n > count)
            n = (unsigned)count;
        int fr = FB_RowOf((int)y);
        if (fr != NO_ROW) {
            volatile uint8_t *dst = FB_Px((unsigned)fr, 0);
            for (unsigned i = (x & PIXEL_SKIP); i < n; i += 2)   // shown pixels = even screen columns
                dst[(x + i) >> 1] = palette_map[src[i]];
        }
        src += n;
        count -= (int)n;
        x = 0;
        y++;
    }
}

// The fb holds palette_map bytes: after a palette change (damage / pickup flash) the status bar and border (complete in
// screens[0], see V_DrawPatch) are converted again; the view is drawn after the palette set, so it needs none.
void FB_PaletteChanged(void)
{
    if (!FB_Direct())
        return;
    int view_x1 = viewwindowx + scaledviewwidth;
    for (int r = 0; r < SCREENHEIGHT; r++) {
        unsigned row = (unsigned)r * SCREENWIDTH;
        if (r < viewwindowy || r >= viewwindowy + viewheight) {
            FB_BlitRange(screens[0] + row, row, SCREENWIDTH);
        } else {
            FB_BlitRange(screens[0] + row, row, viewwindowx);
            FB_BlitRange(screens[0] + row + view_x1, row + (unsigned)view_x1, SCREENWIDTH - view_x1);
        }
    }
}

static void fb_patch(int x, int y, patch_t *patch)
{
    y -= SHORT(patch->topoffset);
    x -= SHORT(patch->leftoffset);
    int w = SHORT(patch->width);
    if (x < 0 || x + w > SCREENWIDTH || y < 0 || y + SHORT(patch->height) > SCREENHEIGHT)
        return;   // as V_DrawPatch: ignored
    for (int col = 0; col < w; col++) {
        if ((x + col) & PIXEL_SKIP)
            continue;
        unsigned cx = (unsigned)(x + col) >> 1;
        column_t *column = (column_t *)((byte *)patch + LONG(patch->columnofs[col]));
        while (column->topdelta != POST_END) {
            const byte *source = (const byte *)column + 3;
            int top = y + column->topdelta;
            for (int i = 0; i < column->length; i++) {
                int fr = FB_RowOf(top + i);
                if (fr != NO_ROW)
                    *FB_Px((unsigned)fr, cx) = palette_map[source[i]];
            }
            column = (column_t *)((byte *)column + column->length + 4);
        }
    }
}

// Status bar etc. (V_DrawPatch): into screens[0] too, which keeps the bar and border complete for a wipe.
void V_DrawPatch(int x, int y, int scrn, patch_t *patch)
{
    V_DrawPatchRam(x, y, scrn, patch);
    if (scrn == 0 && FB_Direct())
        fb_patch(x, y, patch);
}

// Menu, HU, pause (V_DrawPatchDirect): overlays on the view, redrawn every frame: fb only.
void V_DrawPatchDirect(int x, int y, int scrn, patch_t *patch)
{
    if (scrn == 0 && FB_Direct())
        fb_patch(x, y, patch);
    else
        V_DrawPatchDirectRam(x, y, scrn, patch);
}

void V_CopyRect(int srcx, int srcy, int srcscrn, int width, int height, int destx, int desty, int destscrn)
{
    V_CopyRectRam(srcx, srcy, srcscrn, width, height, destx, desty, destscrn);
    if (destscrn == 0 && FB_Direct())
        for (int row = 0; row < height; row++)
            FB_BlitRange(screens[srcscrn] + (srcy + row) * SCREENWIDTH + srcx,
                         (unsigned)((desty + row) * SCREENWIDTH + destx), width);
}

// Wipe start: the level frame before it may exist only in the fb: draw the view into screens[0] again
// (same level state; at most the tics since the last shown frame later).
int wipe_StartScreen(int x, int y, int width, int height)
{
    wipe_run = 1;
    fb_view = 0;
    if (last_gs == GS_LEVEL && gamestate != GS_LEVEL && !level_in_ram)
        R_RenderPlayerView(&players[displayplayer]);
    return wipe_StartScreenRam(x, y, width, height);
}

int wipe_ScreenWipe(int wipeno, int x, int y, int width, int height, int ticks)
{
    int done = wipe_ScreenWipeRam(wipeno, x, y, width, height, ticks);
    if (done)
        wipe_done = 1;
    return done;
}

#if FB_READS
// Exact fuzz needs the Doom index of a fb byte: fuzz_map[fb byte] = fb byte of colormap 6 of that index.
uint8_t fuzz_map[256];   // PSRAM: SRAM has no room, spectres only
void FB_BuildFuzzMap(const uint8_t *colormap6)
{
    for (unsigned i = 0; i < DOOM_PALETTE_ENTRIES; i++)
        fuzz_map[palette_map[i]] = palette_map[colormap6[i]];
}
#endif
#endif
