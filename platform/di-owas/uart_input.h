// SPDX-License-Identifier: Apache-2.0
// uart_input.h — DI-OWAS UART0 input of both games (Doom i_input.c, Wolf3D wolf_input.cpp). The NEORV32 RX FIFO
// holds one byte and a frame takes ~0.3-0.8 s, so the RX interrupt (FIRQ 2, irq_handler) takes every byte: SNES pad
// packets (common/pad_proto.h) are decoded there into a queue of button-state changes (presses during long stalls
// without polls are replayed in order, not lost or merged; Select + Start returns to the game menu), terminal keys
// (bytes < 0x80) go to a ring the game's key parser drains.
#ifndef DIOWAS_UART_INPUT_H
#define DIOWAS_UART_INPUT_H

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define UIN_RX_SIZE 256u                  // terminal autorepeat while the game stalls (power of two)
#define UIN_PQ_SIZE 16                    // queued pad states (full: the last entry is replaced)

void uin_init(void);                      // drop what the loader left, enable the RX interrupt
int uin_key_byte(void);                   // next terminal byte, -1 when none
uint32_t uin_rx_last(void);               // cycle of the last received byte (lone ESC timing)
// The queued pad states into q[UIN_PQ_SIZE + 1], in order; one more 0 (all released) when no valid packet came for
// timeout_cyc while a button was down. Returns the count.
int uin_pad_take(uint16_t *q, uint32_t now, uint32_t timeout_cyc);
bool uin_seen(void);                      // any pad packet or terminal key since uin_init
void irq_handler(void);                   // start.S trap entry, interrupts

#ifdef __cplusplus
}
#endif
#endif
