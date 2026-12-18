#ifndef EXOTINY_H
#define EXOTINY_H
/* FazyRV ExoTiny (HeiChips 2025) map: exotiny.sv, wb_regs.sv, wb_spi.sv. */

#include <stdint.h>

/* ── Memory map ─────────────────────────────────────────────────── */
#define FLASH_BASE 0x00000000UL   /* QSPI flash, continuous read (EBh) */
#define RAM_BASE   0x10000000UL   /* QSPI PSRAM (QPI 0Bh/38h) */
#define REGS_BASE  0x20000000UL
#define SPI_BASE   0x40000000UL

/* wb_regs (adr[4:2]) */
#define REG_GPO     (*(volatile uint32_t *)(REGS_BASE + 0x00U))
#define REG_GPI     (*(volatile uint32_t *)(REGS_BASE + 0x04U))
#define REG_SPICTRL (*(volatile uint32_t *)(REGS_BASE + 0x08U))
#define REG_SIMCHAR (*(volatile uint32_t *)(REGS_BASE + 0x0CU))  /* unmapped: ignored in RTL, char-out in sims */
#define REG_SPISTAT (*(volatile uint32_t *)(REGS_BASE + 0x10U))
#define REG_SPIDATA (*(volatile uint32_t *)(SPI_BASE))

#define GPO_PIN      0x1U   /* gpo[0] = the GPO pad (LCD D/C) */
#define GPO_SOFTCS   0x2U   /* gpo[1]: pad = gpo[0] (not gated by spi_cs) */
#define SPISTAT_RDY  0x1U
#define SPICTRL_SIZE_SHIFT 16U   /* size: 0..3 = 1..4 bytes, sent MSB first from bit 31 */
#define SPICTRL_PRESC_FAST 0U    /* sck = clk / 2 */

/* ── Flash layout ───────────────────────────────────────────────── */
/* WAD 384 KB into flash (as v1): firmware text + data image must stay below. */
#define WAD_FLASH_OFFSET 0x00060000UL

/* ── Doom framebuffer geometry ──────────────────────────────────── */
#define DOOM_SCREEN_WIDTH 320U
#define DOOM_SCREEN_HEIGHT 200U
#define DOOM_PALETTE_ENTRIES 256U

#ifndef F_CPU
#define F_CPU 25000000UL
#endif
#define DOOM_TIC_RATE 35U

/* Time source (Makefile EXO_TIME): tic = one tic per frame (singletics), rdcycle = rvsim only,
 * fabric = m4 tic counter on GPI[5:0] (35 Hz at 50 MHz; rvsim needs -xt). */
#define EXO_TIME_TIC     0
#define EXO_TIME_RDCYCLE 1
#define EXO_TIME_FABRIC  2
#define GPI_TIC_MASK     0x3FU   /* tic_counter TICW = 6: wraps every 64 tics (1.8 s) */
#ifndef EXO_TIME
#define EXO_TIME EXO_TIME_TIC
#endif

#endif /* EXOTINY_H */
