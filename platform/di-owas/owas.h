// SPDX-License-Identifier: Apache-2.0
// owas.h - DI-OWAS platform constants of both games (NEORV32, octal PSRAM); owas_doom.h / owas_wolf.h add their own.
#pragma once

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#ifndef F_CPU
#define F_CPU 50000000UL                   // system clock (ASIC, simulation and FPGA emulation)
#endif

// NEORV32 UART0 (left configured by the bootloader)
#define UART0_BASE      0xFFF50000UL
#define UART0_CTRL      (*(volatile uint32_t *)(UART0_BASE + 0x0U))
#define UART0_DATA      (*(volatile uint32_t *)(UART0_BASE + 0x4U))
#define UART_CTRL_TX_NFULL (1UL << 19)
#define UART_CTRL_TX_EMPTY (1UL << 18)
#define UART_CTRL_RX_NEMPTY (1UL << 16)
#define UART_CTRL_IRQ_RX_NEMPTY (1UL << 20)   // level interrupt (FIRQ 2) while the RX FIFO is not empty
#define UART0_FIRQ_MIE  (1UL << 18)           // mie bit of FIRQ 2

// Frame log: one "FT <frame> <frames> <cycles>" line every FRAME_LOG shown frames (0 = off)
#ifndef FRAME_LOG
#define FRAME_LOG 0
#endif
// Frame checksum: "FC <frame> <crc32>" of the shown frame every FRAME_CRC frames (0 = off)
#ifndef FRAME_CRC
#define FRAME_CRC 0
#endif

void     uart_putc(char c);
void     uart_puts(const char *s);
uint64_t cpu_cycles(void);
uint32_t crc32_buf(const uint8_t *p, uint32_t n);

#ifdef __cplusplus
}
#endif
