// doom_platform.h — what the Doom engine fork asks the platform for (engine w_wad.c: WAD_XIP / WAD_FAB; m_menu.c):
// WAD_FLASH_ADDR (memory-mapped WAD), FAB_WIN_BASE / FAB_WIN_SIZE (fast lump window = the fabric code window).
#ifndef DOOM_PLATFORM_H
#define DOOM_PLATFORM_H

#include "greyhound_v1.h"

#define FAB_WIN_BASE 0x50800000u   // greyhound.ld fabric_code

// engine m_menu.c NO_SAVELOAD (Makefile SAVELOAD=0): the message instead of Load / Save Game
#define NO_SAVELOAD_MSG "LOAD / SAVE IS NOT AVAILABLE\nON GREYHOUND.\n\nPRESS A."

#endif
