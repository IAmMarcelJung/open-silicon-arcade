// SPDX-License-Identifier: Apache-2.0
/* alloca.h - shadows newlib's (found first via -I.). The engine allocas the WAD directory (~18 KB, W_AddFile)
 * and per-texture scratch (r_data.c), more than the 16 KB SRAM1 stack: use the heap instead (never freed,
 * init-time only). Idea from the Greyhound Doom port. */
#ifndef DOOM_ALLOCA_H
#define DOOM_ALLOCA_H
#include <stdlib.h>
#define alloca(size) malloc(size)
#endif
