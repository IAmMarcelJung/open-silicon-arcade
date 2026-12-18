// SPDX-License-Identifier: Apache-2.0
// owas.c - DI-OWAS platform helpers of both games: UART0 output, the cycle counter, CRC32, and the console of the
// shared newlib layer (common/libc_rofs.c).
#include "owas.h"
#include "libc_rofs.h"

#define CRC32_INIT 0xFFFFFFFFU
#define CRC32_POLY 0xEDB88320U             // reflected IEEE 802.3
#define BITS_PER_BYTE 8

void uart_putc(char c)
{
    while ((UART0_CTRL & UART_CTRL_TX_NFULL) == 0U)
        ;
    UART0_DATA = (uint32_t)(uint8_t)c;
}

void uart_puts(const char *s)
{
    while (*s)
        uart_putc(*s++);
}

uint64_t cpu_cycles(void)
{
    uint32_t hi, lo, hi2;
    do {
        __asm__ volatile("rdcycleh %0" : "=r"(hi));
        __asm__ volatile("rdcycle %0" : "=r"(lo));
        __asm__ volatile("rdcycleh %0" : "=r"(hi2));
    } while (hi != hi2);
    return ((uint64_t)hi << 32) | lo;
}

uint32_t crc32_buf(const uint8_t *p, uint32_t n)
{
    uint32_t crc = CRC32_INIT;
    while (n--) {
        crc ^= *p++;
        for (int k = 0; k < BITS_PER_BYTE; k++)
            crc = (crc >> 1) ^ (CRC32_POLY & (0U - (crc & 1U)));
    }
    return ~crc;
}

// start-up progress for the game menu bar: Doom's boot_progress.c counts the console lines and R_Init's dots
__attribute__((weak)) void boot_console_line(void) {}

// stdout / stderr: UART0, "\r\n" line ends
void rofs_console_write(const char *c, size_t n)
{
    for (size_t i = 0; i < n; i++) {
        if (c[i] == '\n' || c[i] == '.')
            boot_console_line();
        if (c[i] == '\n')
            uart_putc('\r');
        uart_putc(c[i]);
    }
}
