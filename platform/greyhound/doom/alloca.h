/* alloca.h — shadows newlib's (found first via -I.). W_AddFile allocas the WAD
 * directory (~18 KB), more than the 8 KB SRAM stack: use the heap (malloc
 * reserve, see I_ZoneBase) instead. Never freed; happens once per WAD. */
#ifndef DOOM_ALLOCA_H
#define DOOM_ALLOCA_H

#include <stdlib.h>

#define alloca(size) malloc(size)

#endif
