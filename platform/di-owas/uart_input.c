// SPDX-License-Identifier: Apache-2.0
// uart_input.c — DI-OWAS UART0 input of both games (uart_input.h).
#include "owas.h"
#include "pad_proto.h"
#include "gamemenu/menu_return.h"
#include "uart_input.h"

#define MSTATUS_MIE 8u

static volatile uint8_t rx_buf[UIN_RX_SIZE];
static volatile uint32_t rx_head, rx_last;   // written by the interrupt
static uint32_t rx_tail;
static pad_dec_t pad_dec;
static volatile uint16_t pad_mask;           // latest state
static volatile uint16_t pq[UIN_PQ_SIZE];    // state changes since the last take
static volatile int pq_n;
static volatile uint32_t pad_last_ok;        // cycle of the last valid packet
static volatile bool seen;

static void pad_byte(uint8_t b)
{
    uint16_t m;
    if (pad_decode(&pad_dec, b, &m) != PAD_DEC_OK)
        return;
    if ((m & (PAD_SELECT | PAD_START)) == (PAD_SELECT | PAD_START))
        owas_exit_to_menu();   // Select + Start: back to the game menu
    if (m != pad_mask) {
        if (pq_n == UIN_PQ_SIZE)
            pq_n--;
        pq[pq_n++] = m;
        pad_mask = m;
    }
    pad_last_ok = (uint32_t)cpu_cycles();
    seen = true;
}

void irq_handler(void)
{
    while (UART0_CTRL & UART_CTRL_RX_NEMPTY) {
        uint8_t c = (uint8_t)UART0_DATA;
        if (pad_dec.st != PAD_DEC_SYNC || c == PAD_SYNC)
            pad_byte(c);
        else if (c < 0x80U && rx_head - rx_tail < UIN_RX_SIZE) {   // terminal keys
            rx_buf[rx_head++ % UIN_RX_SIZE] = c;
            seen = true;
        }
    }
    rx_last = (uint32_t)cpu_cycles();
}

void uin_init(void)
{
    while (UART0_CTRL & UART_CTRL_RX_NEMPTY)   // drop what the loader left
        (void)UART0_DATA;
    UART0_CTRL |= UART_CTRL_IRQ_RX_NEMPTY;
    __asm__ volatile("csrs mie, %0" : : "r"(UART0_FIRQ_MIE));
    __asm__ volatile("csrs mstatus, %0" : : "r"(MSTATUS_MIE));
}

int uin_key_byte(void)
{
    if (rx_tail == rx_head)
        return -1;
    return rx_buf[rx_tail++ % UIN_RX_SIZE];
}

uint32_t uin_rx_last(void) { return rx_last; }
bool uin_seen(void) { return seen; }

int uin_pad_take(uint16_t *q, uint32_t now, uint32_t timeout_cyc)
{
    __asm__ volatile("csrc mstatus, %0" : : "r"(MSTATUS_MIE));
    int n = pq_n;
    for (int k = 0; k < n; k++)
        q[k] = pq[k];
    pq_n = 0;
    if (pad_mask && now - pad_last_ok > timeout_cyc) {   // bridge / script gone: all released
        pad_mask = 0;
        q[n++] = 0;
    }
    __asm__ volatile("csrs mstatus, %0" : : "r"(MSTATUS_MIE));
    return n;
}
