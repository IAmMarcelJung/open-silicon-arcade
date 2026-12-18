// SPDX-License-Identifier: Apache-2.0
// resident.h: the game menu keeps a copy of itself in the octal PSRAM (above everything the games use: Doom and
// Wolf3D stay below 0x21800000) so a game can return to it without a CPU reset (Doom/Wolf3D: pad Select + Start
// or key F12). RES_BASE: reloader stub (copies the menu image back to SRAM0 and jumps to 0); RES_BASE + 0xF8 image
// length, + 0xFC magic "MENU"; the image from RES_BASE + 0x100. MENU_FB / MENU_PAL: the menu's VGA frame + palette.
#ifndef GAMEMENU_RESIDENT_H
#define GAMEMENU_RESIDENT_H
#ifdef __ASSEMBLER__
#define RES_U(x)    x            // also used by the games' start.S (_exit returns to the menu)
#else
#define RES_U(x)    x##U
#endif
#define RES_BASE    RES_U(0x21F00000)
#define RES_LEN     (RES_BASE + RES_U(0xF8))
#define RES_MAGIC   (RES_BASE + RES_U(0xFC))
#define RES_IMAGE   (RES_BASE + RES_U(0x100))
#define MENU_MAGIC  RES_U(0x554E454D)   // "MENU"
#define MENU_FB     RES_U(0x21E00000)   // 320x200, 64 B aligned
#define MENU_PAL    RES_U(0x21E10000)   // 256 B
#endif
