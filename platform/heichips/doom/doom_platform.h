// doom_platform.h — what the Doom engine fork asks the platform for (engine w_wad.c):
// WAD_FLASH_ADDR (memory-mapped WAD). No fast lump window: WAD_FAB stays 0 on ExoTiny.
#ifndef DOOM_PLATFORM_H
#define DOOM_PLATFORM_H

#include "exotiny.h"

#define WAD_FLASH_ADDR (FLASH_BASE + WAD_FLASH_OFFSET)

#endif
