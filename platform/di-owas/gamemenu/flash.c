// SPDX-License-Identifier: Apache-2.0
// flash.c: SPI NOR flash access for the game menu and the flash writer (see flash.h).
#include <neorv32.h>
#include "flash.h"

#define CS 0
static uint32_t crc_tab[256];

static void cmd(uint8_t c) { neorv32_spi_cs_en(CS); neorv32_spi_transfer(c); neorv32_spi_cs_dis(); }

static uint8_t status(void) {
  neorv32_spi_cs_en(CS);
  neorv32_spi_transfer(0x05);
  uint8_t s = neorv32_spi_transfer(0);
  neorv32_spi_cs_dis();
  return s;
}

static void wait_ready(void) { while (status() & 1U) ; }

static void addr24(uint32_t a) {
  neorv32_spi_transfer((uint8_t)(a >> 16));
  neorv32_spi_transfer((uint8_t)(a >> 8));
  neorv32_spi_transfer((uint8_t)a);
}

void flash_init(int prsc, int cdiv) {
  neorv32_spi_setup(prsc, cdiv, 0, 0);
  cmd(0xAB);   // release from deep power-down
  for (uint32_t i = 0; i < 256U; i++) {
    uint32_t c = i;
    for (int k = 0; k < 8; k++) c = (c >> 1) ^ (0xEDB88320U & (0U - (c & 1U)));
    crc_tab[i] = c;
  }
}

uint32_t flash_jedec_id(void) {
  neorv32_spi_cs_en(CS);
  neorv32_spi_transfer(0x9F);
  uint32_t id = neorv32_spi_transfer(0);
  id = (id << 8) | neorv32_spi_transfer(0);
  id = (id << 8) | neorv32_spi_transfer(0);
  neorv32_spi_cs_dis();
  return id;
}

void flash_read(uint32_t addr, uint8_t *dst, uint32_t len) {
  neorv32_spi_cs_en(CS);
  neorv32_spi_transfer(0x03);
  addr24(addr);
  while (len--) *dst++ = neorv32_spi_transfer(0);
  neorv32_spi_cs_dis();
}

void flash_erase_sector(uint32_t addr) {
  cmd(0x06);
  neorv32_spi_cs_en(CS);
  neorv32_spi_transfer(0xD8);
  addr24(addr);
  neorv32_spi_cs_dis();
  wait_ready();
}

void flash_program(uint32_t addr, const uint8_t *src, uint32_t len) {
  while (len) {
    uint32_t n = FLASH_PAGE - (addr & (FLASH_PAGE - 1U));
    if (n > len) n = len;
    cmd(0x06);
    neorv32_spi_cs_en(CS);
    neorv32_spi_transfer(0x02);
    addr24(addr);
    for (uint32_t i = 0; i < n; i++) neorv32_spi_transfer(src[i]);
    neorv32_spi_cs_dis();
    wait_ready();
    addr += n; src += n; len -= n;
  }
}

uint32_t crc32_update(uint32_t crc, const uint8_t *p, uint32_t n) {
  while (n--) crc = crc_tab[(crc ^ *p++) & 0xFFU] ^ (crc >> 8);
  return crc;
}
