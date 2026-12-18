// SPDX-License-Identifier: Apache-2.0
// menu_colours.h — the one colour set of every game menu, loading screen and sign-on screen on every platform
// (Greyhound boot menu + Wolf3D sign-on, DI-OWAS game menu, ...), as 0xRRGGBB. Each platform maps them to its display
// format (the exact colour where the format has it, else the nearest); no platform keeps its own defaults.
// Read by C code and by menu_colours.py (menu_cfg.py, mksignon.py, the DI-OWAS logo key).
#ifndef COMMON_MENU_COLOURS_H
#define COMMON_MENU_COLOURS_H

#define MENU_RGB_BG     0x0000AAu   // dark blue: background
#define MENU_RGB_FG     0xFFFFFFu   // white: text, logo
#define MENU_RGB_HI     0xFFAA00u   // gold: selection and progress bars, countdown, logo pins, loading fill
#define MENU_RGB_HI_DIM 0xAA5500u   // dark gold: edges of lit loading dots (DI-OWAS logo ring)

// RGB222 (TinyVGA levels 0x00/0x55/0xAA/0xFF; DI-OWAS vga_soft identity palette: byte = R1 R0 G1 G0 B1 B0)
#define MENU_CH_MAX     3u
#define MENU_CH_FULL    255u
#define MENU_RGB222_LVL(v)  (((v) * MENU_CH_MAX + MENU_CH_FULL / 2u) / MENU_CH_FULL)
#define MENU_RGB222(c)  ((MENU_RGB222_LVL((c) >> 16 & 0xFFu) << 4) | (MENU_RGB222_LVL((c) >> 8 & 0xFFu) << 2) | \
                         MENU_RGB222_LVL((c) & 0xFFu))

#endif
