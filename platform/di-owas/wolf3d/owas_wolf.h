// SPDX-License-Identifier: Apache-2.0
// owas_wolf.h - DI-OWAS platform constants for the Wolfenstein 3D port (NEORV32, octal PSRAM); shared ones in ../owas.h
#pragma once

#include <stddef.h>
#include <stdint.h>

#include "../owas.h"

#ifdef __cplusplus
extern "C" {
#endif

// eFPGA vga_soft scan-out (320x200, 8-bit index -> RGB222 palette) and the crypto DMA (bypass = copy)
#define VGA_REG(off)       (*(volatile uint32_t *)(0xF1000000UL + (off)))
#define VGA_CTRL           VGA_REG(0x00U)
#define VGA_FRAME_BASE     VGA_REG(0x04U)
#define VGA_PAL_BASE       VGA_REG(0x08U)
#define VGA_ID             VGA_REG(0x10U)
#define VGA_ID_VALUE       0x56474101UL
#define MGR_SLOT0_CTRL     (*(volatile uint32_t *)0xF0001004UL)
#define SLOT_CTRL_PMOD_EN  (1UL << 3)
#define SLOT_CTRL_DECOUPLE 0x3UL      // reset state: decouple request + force
#define CRYPTO_REG(off)    (*(volatile uint32_t *)(0xF5000000UL + (off)))
#define CRYPTO_CTRL        CRYPTO_REG(0x00U)
#define CRYPTO_SRC_ADDR    CRYPTO_REG(0x50U)
#define CRYPTO_DST_ADDR    CRYPTO_REG(0x54U)
#define CRYPTO_DMA_BLOCKS  CRYPTO_REG(0x58U)   // 16 B blocks
#define CRYPTO_GO          CRYPTO_REG(0x5CU)
#define CRYPTO_DMA_STATUS  CRYPTO_REG(0x60U)
#define CRYPTO_CTRL_BYPASS 0x2U
#define DMA_ST_DONE        0x2U
#define DMA_ST_ERROR       0x4U
#define DMA_POLL_LIMIT     1000000U

// Input: terminal keys + SNES pad packets on UART0 RX (wolf_input.cpp); 0 = attract loop only
#ifndef WOLF_INPUT
#define WOLF_INPUT 1
#endif
// Display on the vga_soft scan-out (off without its ID, e.g. in owsim)
#ifndef WOLF_VGA
#define WOLF_VGA 1
#endif

const void *flash_file_map(const char *path, size_t *len);

#ifdef __cplusplus
}
#endif
