// psram.h — EF_PSRAM_CTRL modes for the board's APS1604M (2 MB QSPI PSRAM).
// SPI : cmd/addr/data on 1 line (03/02), controller reset default.
// QSPI: cmd on 1 line, addr/data on 4 (EB + 6 wait / 38); chip stays in SPI mode.
// QPI : all on 4 lines; the chip is switched with 35 and back with F5 (stateful!).
// The PSRAM is powered from the main 3V3, so its mode survives SoC power rounds.
#ifndef COMMON_PSRAM_H
#define COMMON_PSRAM_H

#include <stdint.h>

// Controller passes HADDR[22:0]; bit 23 selects its config registers.
#define PSRAM_MAX_SIZE (8u << 20)

typedef enum { PSRAM_MODE_SPI, PSRAM_MODE_QSPI, PSRAM_MODE_QPI, PSRAM_MODE_COUNT } psram_mode_t;

// Data window (PSRAM_BASE, or a RAM array on host builds).
volatile uint8_t *psram_mem(void);
// Exit QPI + reset the chip (66/99), controller to SPI.
void psram_reset(void);
void psram_set_mode(psram_mode_t mode);
const char *psram_mode_name(psram_mode_t mode);
// Size by address aliasing (power of two, up to PSRAM_MAX_SIZE). Clobbers a few words.
uint32_t psram_detect_size(void);

#endif
