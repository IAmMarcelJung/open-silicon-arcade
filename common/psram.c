// psram.c — EF_PSRAM_CTRL mode switching (see psram.h).
#include <stddef.h>

#include "psram.h"

#ifdef HOST_BUILD
#include <stdlib.h>
static volatile uint8_t *host_psram;
#define PSRAM_PTR (host_psram ? host_psram : (host_psram = calloc(1, PSRAM_MAX_SIZE)))
#else
#include <soc.h>
#define PSRAM_PTR ((volatile uint8_t *)PSRAM_BASE)
#endif

// Config register = one HADDR bit inside the bit-23 config window.
#define CFG_WINDOW_BIT 23
#define CFG_RD_CMD     8
#define CFG_WR_CMD     9
#define CFG_EQPI_CMD   10
#define CFG_XQPI_CMD   11
#define CFG_WAIT       12
#define CFG_MODE       13
#define CFG_ENTER_QPI  14
#define CFG_EXIT_QPI   15

#define MODE_SPI  0u
#define MODE_QSPI 1u
#define MODE_QPI  2u

// APS1604M commands.
#define CMD_READ        0x03
#define CMD_WRITE       0x02
#define CMD_QUAD_READ   0xEB
#define CMD_QUAD_WRITE  0x38
#define CMD_ENTER_QPI   0x35
#define CMD_EXIT_QPI    0xF5
#define CMD_RESET_EN    0x66
#define CMD_RESET       0x99
#define QUAD_READ_WAIT  6
#define CMD_FAST_READ   0x0B          // QPI: 4 wait cycles (2 sck less than EB)
#define QPI_FAST_WAIT   4
#ifndef PSRAM_QPI_FAST_READ
#define PSRAM_QPI_FAST_READ 0
#endif

#define DETECT_MIN_SIZE (64u << 10)
#define DETECT_MARKER   0x5A17C0DEu

static const char *const mode_names[PSRAM_MODE_COUNT] = {"SPI", "QSPI", "QPI"};

volatile uint8_t *psram_mem(void)
{
    return PSRAM_PTR;
}

static void cfg_write(unsigned reg, uint32_t value)
{
#ifdef HOST_BUILD
    (void)reg; (void)value;
#else
    *(volatile uint32_t *)(PSRAM_BASE + (1u << CFG_WINDOW_BIT) + (1u << reg)) = value;
#endif
}

// Any data access while ENTER_QPI is set sends EQPI_CMD alone (8 sck): a generic short command.
static void short_cmd(uint8_t cmd, unsigned framing)
{
    cfg_write(CFG_MODE, framing);
    cfg_write(CFG_EQPI_CMD, cmd);
    cfg_write(CFG_ENTER_QPI, 1);
    (void)*(volatile uint32_t *)PSRAM_PTR;
    cfg_write(CFG_ENTER_QPI, 0);
    cfg_write(CFG_EQPI_CMD, CMD_ENTER_QPI);
}

static void set_rw(uint8_t rd, uint8_t wr, unsigned wait, unsigned mode)
{
    cfg_write(CFG_RD_CMD, rd);
    cfg_write(CFG_WR_CMD, wr);
    cfg_write(CFG_WAIT, wait);
    cfg_write(CFG_MODE, mode);
}

static psram_mode_t cur_mode = PSRAM_MODE_SPI;

// In SPI mode the chip reads QPI-framed F5 as C0 (wrap toggle); the reset below undoes it.
void psram_reset(void)
{
    short_cmd(CMD_EXIT_QPI, MODE_QPI);
    short_cmd(CMD_RESET_EN, MODE_SPI);
    short_cmd(CMD_RESET, MODE_SPI);
    set_rw(CMD_READ, CMD_WRITE, 0, MODE_SPI);
    cur_mode = PSRAM_MODE_SPI;
}

void psram_set_mode(psram_mode_t mode)
{
    if (cur_mode == PSRAM_MODE_QPI && mode != PSRAM_MODE_QPI)
        short_cmd(CMD_EXIT_QPI, MODE_QPI);
    switch (mode) {
    case PSRAM_MODE_SPI:
        set_rw(CMD_READ, CMD_WRITE, 0, MODE_SPI);
        break;
    case PSRAM_MODE_QSPI:
        set_rw(CMD_QUAD_READ, CMD_QUAD_WRITE, QUAD_READ_WAIT, MODE_QSPI);
        break;
    case PSRAM_MODE_QPI:
        if (cur_mode != PSRAM_MODE_QPI)
            short_cmd(CMD_ENTER_QPI, MODE_SPI);
        if (PSRAM_QPI_FAST_READ)
            set_rw(CMD_FAST_READ, CMD_QUAD_WRITE, QPI_FAST_WAIT, MODE_QPI);
        else
            set_rw(CMD_QUAD_READ, CMD_QUAD_WRITE, QUAD_READ_WAIT, MODE_QPI);
        break;
    default:
        return;
    }
    cur_mode = mode;
}

const char *psram_mode_name(psram_mode_t mode)
{
    return mode < PSRAM_MODE_COUNT ? mode_names[mode] : "?";
}

uint32_t psram_detect_size(void)
{
    volatile uint32_t *base = (volatile uint32_t *)PSRAM_PTR;
    base[0] = DETECT_MARKER;
    if (base[0] != DETECT_MARKER)
        return 0;
    for (uint32_t s = DETECT_MIN_SIZE; s < PSRAM_MAX_SIZE; s <<= 1) {
        base[s / sizeof(uint32_t)] = ~DETECT_MARKER ^ s;
        if (base[0] != DETECT_MARKER)
            return s;
    }
    return PSRAM_MAX_SIZE;
}
