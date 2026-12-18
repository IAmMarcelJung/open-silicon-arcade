// SPDX-License-Identifier: Apache-2.0
// gamedir.h: game directory in the SPI flash (written by tools/mkflash.py). Flash layout:
//   0x000000 game menu executable (NEORV32 bootloader auto-boot image), 0x010000 directory, games from 0x100000.
#ifndef GAMEMENU_GAMEDIR_H
#define GAMEMENU_GAMEDIR_H
#include <stdint.h>

#define GAMEDIR_ADDR  0x010000U
#define GAMEDIR_MAGIC 0x52494447U   // "GDIR"
#define GAMEDIR_MAX   8

typedef struct {
  char     name[16];   // zero padded
  uint32_t flash;      // flash offset of the raw image
  uint32_t size;       // bytes
  uint32_t load;       // load (and entry) address
  uint32_t crc;        // CRC32 of the image
} game_t;

typedef struct {
  uint32_t magic;
  uint32_t count;
  game_t   game[GAMEDIR_MAX];
} gamedir_t;

#endif
