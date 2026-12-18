// SPDX-License-Identifier: Apache-2.0
// wolf_input.h - DI-OWAS Wolf3D input: terminal keys and SNES pad packets over UART0 RX (WOLF_INPUT=1)
#pragma once

#include <SDL.h>

void wi_init(void);                    // RX interrupt on, drop what the loader left
bool wi_poll(SDLKey *sym, bool *down); // next key event for SDL_PollEvent (false = none, ends one event loop)
bool wi_active(void);                  // any key or pad packet seen (else IN_Ack auto-acks: attract loop)
extern "C" void irq_handler(void);     // start.S trap entry, interrupts only
