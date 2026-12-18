#ifndef GREYHOUND_V1_H
#define GREYHOUND_V1_H

/* ── Memory map ─────────────────────────────────────────────────── */
#define FLASH_BASE 0x00000000UL
#define SRAM_BASE 0x10000000UL
#define SRAM_SIZE (8U * 1024U)
#define PSRAM_BASE 0x20000000UL
#define UART_BASE 0x30000000UL
#define FABRIC_CONFIG_BASE 0x40000000UL
#define FABRIC_BASE 0x50000000UL

/* ── Flash layout ───────────────────────────────────────────────── */
/* WAD starts 384 KB into flash, safely above the ~307 KB firmware.   */
/* Board flash is 4 MB; the 1 MB offset wasted ~640 KB the stripped   */
/* WAD needs.  Keep this in sync with Makefile truncate + flash_fs[]. */
/* SOUND=1 (Makefile): -DWAD_FLASH_OFFSET=0x00030000UL (layout C, the WAD keeps the DS lumps). */
#ifndef WAD_FLASH_OFFSET
#define WAD_FLASH_OFFSET 0x00060000UL
#endif
/* Flash offset the image is linked for (Makefile IMAGE_BASE; multi-game flash). */
#ifndef IMAGE_BASE
#define IMAGE_BASE 0x00000000UL
#endif
#define WAD_FLASH_ADDR (FLASH_BASE + IMAGE_BASE + WAD_FLASH_OFFSET)

/* ── Fabric code window (CODE_STORE=fabric): icache_fb CODE_BITS (Makefile FAB_CODE_BITS, per design) ── */
#ifndef FAB_CODE_BITS
#define FAB_CODE_BITS 20
#endif
#define FAB_WIN_SIZE (1UL << FAB_CODE_BITS)

/* ── Doom framebuffer geometry ──────────────────────────────────── */
#define DOOM_SCREEN_WIDTH 320U
#define DOOM_SCREEN_HEIGHT 200U
#define DOOM_PALETTE_ENTRIES 256U

/* ── CPU clock and timing ───────────────────────────────────────── */
/* F_CPU / UART_BAUDRATE come from config.mk via -D; fallbacks below. */
#ifndef F_CPU
#define F_CPU 25175000UL
#endif
#ifndef UART_BAUDRATE
#define UART_BAUDRATE 115200UL
#endif
/* Doom timer: ~35 tics/sec derived from rdcycle CSR                 */
#define DOOM_TIC_RATE 35U
#define CYCLES_PER_TIC (F_CPU / DOOM_TIC_RATE)

#endif /* GREYHOUND_V1_H */
