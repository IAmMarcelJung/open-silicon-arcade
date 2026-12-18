// SPDX-License-Identifier: Apache-2.0
// owas_doom.h - DI-OWAS platform constants for the Doom port (NEORV32, octal PSRAM); shared ones in ../owas.h
#pragma once

#include "../owas.h"

#define TICRATE_HZ      35U
#define CYCLES_PER_TIC  (F_CPU / TICRATE_HZ)

// Keyboard over UART0 RX (terminal: picocom -b 19200 /dev/ttyUSB0), 0 = no input
#ifndef DOOM_INPUT
#define DOOM_INPUT 1
#endif
