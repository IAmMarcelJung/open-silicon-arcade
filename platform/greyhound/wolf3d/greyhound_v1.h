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

/* ── Flash layout: code at 0, data pack (tools/mkpak.py) at DATA_FLASH_OFFSET (Makefile). ── */
#ifndef DATA_FLASH_OFFSET
#define DATA_FLASH_OFFSET 0x00100000UL
#endif
/* Flash offset the image is linked for (Makefile IMAGE_BASE; multi-game flash). */
#ifndef IMAGE_BASE
#define IMAGE_BASE 0x00000000UL
#endif
#define DATA_FLASH_ADDR (FLASH_BASE + IMAGE_BASE + DATA_FLASH_OFFSET)

/* ── CPU clock (config.mk via -D) ───────────────────────────────── */
#ifndef F_CPU
#define F_CPU 25175000UL
#endif
/* CPU clocks per fabric clock (half-rate fabric core on ce: 2). */
#ifndef FABRIC_CLK_DIV
#define FABRIC_CLK_DIV 1
#endif
#ifndef UART_BAUDRATE
#define UART_BAUDRATE 115200UL
#endif

#endif /* GREYHOUND_V1_H */
