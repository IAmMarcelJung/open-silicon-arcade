// pad_uart.c — SNES pad packets over EF_UART RX (PAD_UART.md).
// EF_UART quirks (RTL): RX_FIFO_LEVEL is 4 bits for 16 entries -> a full FIFO reads 0, then only RXF
// tells; RIS bits are sticky until written to IC and re-set every cycle while the cause holds.
// Overrun drops the NEW byte, so the FIFO holds an older contiguous run: it is still parsed, and the
// parser restarts its SYNC hunt afterwards (CRC rejects a packet spanning the gap). Never flushes,
// never blocks: the worst case is stale data until the next keepalive.
#include "pad_uart.h"

#include <EF_UART.h>
#include <EF_UART_regs.h>
#include <soc.h>
#include "cpu.h"

#ifndef BAUDRATE
#define BAUDRATE 115200UL
#endif
#define PAD_UART_OVERSAMPLE 8UL
#define PAD_TIMEOUT_MS      200UL
#define PAD_MS_PER_S        1000UL
#define PAD_TIMEOUT_CYC     (F_CPU / PAD_MS_PER_S * PAD_TIMEOUT_MS)
#define PAD_FIFO_DEPTH      16u
#define PAD_BYTE_MASK       0xFFu
#define PAD_ERR_FLAGS       (EF_UART_OR_FLAG | EF_UART_FE_FLAG | EF_UART_BRK_FLAG | EF_UART_PRE_FLAG)

static volatile EF_UART_TYPE *const uart = (volatile EF_UART_TYPE *)UART0_BASE;
static pad_dec_t dec;
static volatile uint16_t mask, seen;
static volatile bool timed_out = true;
static uint32_t last_ok;
static pad_errors_t err;

static void take(uint8_t b)
{
    uint16_t m;
    switch (pad_decode(&dec, b, &m)) {
    case PAD_DEC_BAD:
        err.bad++;
        return;
    case PAD_DEC_OK:
        mask = m;
        seen |= mask;
        timed_out = false;
        last_ok = cpu_cycles();
        err.packets++;
        return;
    default:
        return;
    }
}

void pad_init(void)
{
    EF_UART_setGclkEnable(UART0_BASE, 1);
    EF_UART_enable(UART0_BASE);
    EF_UART_enableRx(UART0_BASE);
    EF_UART_enableTx(UART0_BASE);
    EF_UART_disableLoopBack(UART0_BASE);
    EF_UART_disableGlitchFilter(UART0_BASE);
    EF_UART_setDataSize(UART0_BASE, PAD_BITS_PER_BYTE);
    EF_UART_setTwoStopBitsSelect(UART0_BASE, false);
    EF_UART_setParityType(UART0_BASE, NONE);
    EF_UART_setTimeoutBits(UART0_BASE, 0);
    EF_UART_setRxFIFOThreshold(UART0_BASE, 0);
    EF_UART_setPrescaler(UART0_BASE, F_CPU / (BAUDRATE * PAD_UART_OVERSAMPLE) - 1);
    uart->RX_FIFO_FLUSH = 1;
    uart->IC = PAD_ERR_FLAGS | EF_UART_RXF_FLAG | EF_UART_RXA_FLAG;
    dec.st = PAD_DEC_SYNC;
    mask = 0;
    timed_out = true;
}

void pad_poll(void)
{
    unsigned n = uart->RX_FIFO_LEVEL;
    uint32_t ris = uart->RIS;
    if (ris & (PAD_ERR_FLAGS | EF_UART_RXF_FLAG)) {
        uart->IC = ris & (PAD_ERR_FLAGS | EF_UART_RXF_FLAG);
        if (n == 0 && (uart->RIS & EF_UART_RXF_FLAG))   // still full after the clear: level wrapped
            n = PAD_FIFO_DEPTH;
        err.overrun += !!(ris & EF_UART_OR_FLAG);
        err.frame += !!(ris & (EF_UART_FE_FLAG | EF_UART_PRE_FLAG));
        err.brk += !!(ris & EF_UART_BRK_FLAG);
    }
    for (; n; n--)
        take((uint8_t)(uart->RXDATA & PAD_BYTE_MASK));
    if (ris & PAD_ERR_FLAGS)
        dec.st = PAD_DEC_SYNC;   // gap in the stream
    if (ris & EF_UART_BRK_FLAG) {   // line held low: bridge off/unplugged (R7 pull-down)
        mask = 0;
        timed_out = true;
    }
    if (!timed_out && cpu_cycles() - last_ok > PAD_TIMEOUT_CYC) {
        timed_out = true;
        mask = 0;
        err.timeouts++;
    }
}

uint16_t pad_state(void) { return mask; }
uint16_t pad_take_seen(void)
{
    uint16_t r = seen | mask;
    seen = 0;
    return r;
}
bool pad_timed_out(void) { return timed_out; }
const pad_errors_t *pad_errors(void) { return &err; }
