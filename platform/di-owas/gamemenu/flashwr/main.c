// SPDX-License-Identifier: Apache-2.0
// flashwr: writes a flash image (tools/mkflash.py) into the SPI flash. Loaded with fast_run.py at 0x20000000 together
// with its payload: this program in the first 64 KB, then at PAYLOAD a header (magic "GIMG", length, CRC32) and the
// image. Erases the needed 64 KB sectors, programs, reads everything back and checks the CRC. Prints FLASHWR OK/ERR.
#include <neorv32.h>
#include "../flash.h"

#define BAUD    19200
#define PAYLOAD 0x20010000U
#define MAGIC   0x474D4947U   // "GIMG"
#define CHUNK   4096U

static uint8_t buf[CHUNK] __attribute__((aligned(4)));

static void fail(const char *m, uint32_t a, uint32_t b) {
  neorv32_uart0_printf("FLASHWR ERR %s %x %x\n", m, a, b);
  for (;;);
}

int main(void) {
  neorv32_rte_setup();
  neorv32_uart0_setup(BAUD, 0);
  const uint32_t *h = (const uint32_t *)PAYLOAD;
  const uint8_t *img = (const uint8_t *)(PAYLOAD + 16U);
  uint32_t len = h[1], crc_ref = h[2];
  neorv32_uart0_printf("\nflashwr: image %u bytes, crc %x\n", len, crc_ref);
  if (h[0] != MAGIC) fail("magic", h[0], MAGIC);
  if (!neorv32_spi_available()) fail("no SPI host", 0, 0);
  flash_init(CLK_PRSC_4, 0);
  uint32_t id = flash_jedec_id(), cap = id & 0xFFU;
  neorv32_uart0_printf("flash JEDEC %x\n", id);
  if (cap < 16U || cap > 24U || (1U << cap) < len) fail("capacity", id, len);   // 3-byte addressing: <= 16 MB
  if (crc32_update(0xFFFFFFFFU, img, len) != ~crc_ref) fail("payload crc", 0, crc_ref);

  uint32_t sectors = (len + FLASH_SECTOR - 1U) / FLASH_SECTOR;
  for (uint32_t s = 0; s < sectors; s++) {
    flash_erase_sector(s * FLASH_SECTOR);
    neorv32_uart0_printf("erase %u/%u\r", s + 1, sectors);
  }
  neorv32_uart0_printf("\n");
  for (uint32_t a = 0; a < len; a += CHUNK) {
    uint32_t n = len - a < CHUNK ? len - a : CHUNK;
    for (uint32_t i = 0; i < n; i++) buf[i] = img[a + i];
    flash_program(a, buf, n);
    if ((a & 0x3FFFFU) == 0) neorv32_uart0_printf("program %u KB\r", a >> 10);
  }
  neorv32_uart0_printf("\nverify\n");
  uint32_t crc = 0xFFFFFFFFU;
  for (uint32_t a = 0; a < len; a += CHUNK) {
    uint32_t n = len - a < CHUNK ? len - a : CHUNK;
    flash_read(a, buf, n);
    crc = crc32_update(crc, buf, n);
  }
  crc = ~crc;
  if (crc != crc_ref) fail("verify crc", crc, crc_ref);
  neorv32_uart0_printf("FLASHWR OK %u %x\n", len, crc);
  for (;;);
  return 0;
}
