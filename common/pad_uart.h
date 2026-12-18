// pad_uart.h — SNES pad state from an external bridge over SoC UART RX (protocol: PAD_UART.md).
#ifndef COMMON_PAD_UART_H
#define COMMON_PAD_UART_H

#include <stdbool.h>
#include <stdint.h>

#include "pad_proto.h"   // button bits, packet decoder

typedef struct {
    uint32_t packets;   // valid packets
    uint32_t bad;       // dropped bytes while hunting SYNC / bad CRC
    uint32_t overrun, frame, brk;
    uint32_t timeouts;  // valid -> timed out transitions
} pad_errors_t;

void pad_init(void);             // UART0 RX at BAUDRATE, flush, state = released
void pad_poll(void);             // drain FIFO + parse; cheap when empty (2 reads); any context
uint16_t pad_state(void);        // current mask, 0 while timed out
uint16_t pad_take_seen(void);    // OR of all masks since the last call (taps shorter than a poll gap)
bool pad_timed_out(void);        // no valid packet for PAD_TIMEOUT_MS (also before the first one)
const pad_errors_t *pad_errors(void);

#endif
