// SPDX-License-Identifier: Apache-2.0
// fb.h - DI-OWAS "fb" for the Greyhound FB_VIEW strip renderer (fb_view.h): the fb is the 320x200 PSRAM
// screenBuffer itself (view composed in SRAM strips, written there as words), shown by the normal blit + flip.
#pragma once
#define FB_WIDTH  320
#define FB_HEIGHT 200
#define FBV_SCREENBUF 1   // fb byte = palette index (no colour map), view lies in screenBuffer
