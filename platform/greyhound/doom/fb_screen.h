// fb_screen.h — FB_RENDER: during gameplay the renderer, status bar, menu and HU draw straight into the fabric
// framebuffer through palette_map; screens[0] (PSRAM) is only used while it is needed (wipe, automap, menu open,
// non-level screens), where everything draws as in stock Doom and I_FinishUpdate copies screens[0] to the fb.
// The destination switch is FB_Direct(); no fb reads (fb reads fail >= 20 MHz on the vga fb) except FB_READS=1.
#ifndef ENGINE_FB_SCREEN_H
#define ENGINE_FB_SCREEN_H

#include <stdint.h>

#include "doomtype.h"
#include "doomdef.h"
#include "greyhound_v1.h"
#include "fb.h"
#include "r_rows.h"

#ifndef FB_RENDER
#define FB_RENDER 0
#endif
#ifndef FB_READS
#define FB_READS 0
#endif

// fb row of the first drawn row (the shown rows are centred: letterbox 10, fullscreen 0).
#define FB_VIEW_Y0 ((FB_HEIGHT - DISPLAY_ROWS) / 2)

#if FB_RENDER
#ifdef RENDER_HIGH_DETAIL
#error "FB_RENDER needs low-detail rendering (RENDER_DETAIL=low)"
#endif
#ifdef RENDER_ALL_ROWS
#error "FB_RENDER needs the shown-rows renderer (RENDER_ROWS=shown)"
#endif

extern uint8_t palette_map[DOOM_PALETTE_ENTRIES];

// DITHER=1 (Makefile): the view drawers pick one of 4 maps by the pixel's (fb row & 1, fb col & 1): the same colour
// rounds up or down per neighbour (2x2 ordered dither). Status bar, HUD, menu, patches and the wipe keep palette_map.
#ifndef DITHER
#define DITHER 0
#endif
#if DITHER && !FB_RENDER
#error "DITHER=1 needs FB_RENDER=1"
#endif
#define DITHER_MAPS      4U
#define DITHER_MAP_SHIFT 8U     // palette_dmap map k starts at k << 8 (256 entries)
#if DITHER
extern uint8_t palette_dmap[DITHER_MAPS * DOOM_PALETTE_ENTRIES];
#endif
extern int fb_view;   // cached FB_Direct() for this frame's view drawers (I_UpdateNoBlit)

// 1: this frame draws straight into the fb.
int FB_Direct(void);
// After a frame is shown (I_FinishUpdate): returns 1 when screens[0] must be copied to the fb.
int FB_FrameShown(void);
// fb row of Doom row r (-1: row not shown).
int FB_RowOf(int r);
// Doom palette indices src[0..count) as screens[0] bytes [ofs, ofs + count) into the fb; only the shown pixels.
void FB_BlitRange(const uint8_t *src, unsigned ofs, int count);
// Palette changed: convert the persistent screen parts (status bar, border) again.
void FB_PaletteChanged(void);
#if FB_READS
void FB_BuildFuzzMap(const uint8_t *colormap6);
#endif

// fb byte address of the drawn row k's pixel column cx.
static inline volatile uint8_t *FB_Px(unsigned fbrow, unsigned cx)
{
    return fb_mem() + fbrow * FB_WIDTH + cx;
}
#endif

#endif
