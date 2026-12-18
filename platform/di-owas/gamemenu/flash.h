// SPDX-License-Identifier: Apache-2.0
// flash.h: SPI NOR flash on the NEORV32 SPI host, chip select 0 (Nexys games variant: Pmod JA), 3-byte addresses,
// standard commands (03 read, 02 page program, D8 64 KB erase, 06 write enable, 05 status, 9F JEDEC ID, AB wake).
#ifndef GAMEMENU_FLASH_H
#define GAMEMENU_FLASH_H
#include <stdint.h>

#define FLASH_SECTOR 0x10000U   // 64 KB erase block
#define FLASH_PAGE   256U

void     flash_init(int prsc, int cdiv);                 // NEORV32 SPI clock = clk / (2 * prsc_div * (1 + cdiv))
uint32_t flash_jedec_id(void);                           // manufacturer << 16 | type << 8 | capacity (2^n bytes)
void     flash_read(uint32_t addr, uint8_t *dst, uint32_t len);
void     flash_erase_sector(uint32_t addr);
void     flash_program(uint32_t addr, const uint8_t *src, uint32_t len);   // any length, split at page borders
uint32_t crc32_update(uint32_t crc, const uint8_t *p, uint32_t n);         // crc = ~0 at start, ~crc at the end

#endif
