// fb_view.h — FB_VIEW=1: the 3D view is rendered at fb resolution straight into the fabric fb
// (sdl_shim.cpp). Game coordinates stay 320x200; the fb shows x/2 and y*3/5, so the view is
// projected at fb width and its heights scaled by the fb row ratio (original 4:3 look kept).
// Everything else (status bar, menus) still goes through the PSRAM screenBuffer, copied only when dirty.
#ifndef FB_VIEW_H
#define FB_VIEW_H

#ifndef FB_VIEW
#define FB_VIEW 0
#endif

#ifndef FBV_MODE
#define FBV_MODE 2
#endif
// FBV_MODE: 0 = draw into the shown fb (Wolf's clear-then-overdraw flickers; timing what-if),
// 1 = fb-size back buffer in PSRAM, copied to the fb, 2 = strips: rays + sprites recorded first,
// then each FBV_STRIP_W-column strip is composed in a stack (SRAM) buffer and written to the fb once.
#define FBV_DIRECT  0
#define FBV_BUFFER  1
#define FBV_STRIPS_MODE 2
#define FBV_STRIPS (FB_VIEW && FBV_MODE == FBV_STRIPS_MODE)
#ifndef FBV_STRIP_W
#define FBV_STRIP_W 8
#endif

#if FB_VIEW
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
#include "fb.h"
#ifdef __cplusplus
}
#endif

#define FBV_SRC_W 320
#define FBV_SRC_H 200
#define FBV_DST_W FB_WIDTH
#define FBV_DST_H FB_HEIGHT
// Source columns per fb column (CalcRotate's pixel-to-angle step).
#define FBV_COL_STEP (FBV_SRC_W / FBV_DST_W)
// Horizontal size relative to vertical size of a fb view pixel vs the 320x200 original (5/6).
#define FBV_XSCALE(v) ((unsigned)(v) * FBV_SRC_H / (FBV_COL_STEP * FBV_DST_H))
// Vertical size relative to horizontal size (inverse, 6/5): heights of a fb-width projection.
#define FBV_YSCALE(v) ((v) * (FBV_COL_STEP * FBV_DST_H) / FBV_SRC_H)

#ifdef __cplusplus
extern "C" {
#endif
extern int fbv_w, fbv_h;                    // view size in fb pixels
// View rectangle in 320x200 coordinates -> fb rectangle (fbv_w/fbv_h + its origin).
void fbv_set_view(int x, int y, int w, int h);
uint8_t *fbv_view_base(void);               // fb address of the view's top-left pixel
extern uint8_t fbv_palette[256];            // palette index -> fb colour (current palette)
void fbv_view_drawn(void);                  // the next flip shows a frame whose view is already in the fb
void fbv_mark_dirty(const void *pixels);    // a surface with these pixels was locked for writing
void fbv_mark_rect(const void *pixels, int x, int y, int w, int h);   // same, that rectangle only
#ifdef __cplusplus
}
#endif
#if FBV_SCREENBUF
#define FBV_PIX(c) (c)                       // FBV_SCREENBUF (DI-OWAS fb.h): fb byte = palette index
#else
#define FBV_PIX(c) (fbv_palette[(c)])
#endif
#else
#define FBV_COL_STEP 1
#define FBV_XSCALE(v) (v)
#define FBV_PIX(c) (c)
#endif
#endif
