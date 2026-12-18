// SPDX-License-Identifier: Apache-2.0
// i_input.h - DI-OWAS Doom input: terminal keys and SNES pad packets over UART0 RX (DOOM_INPUT=1)
#pragma once

void I_InputInit(void);   // RX interrupt on, drop what the loader left
void I_InputTic(void);    // from I_StartTic: decode received bytes into Doom key events
void irq_handler(void);   // start.S trap entry, interrupts only
