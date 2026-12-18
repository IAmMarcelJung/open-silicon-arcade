// frame_mark.h — FRAME_MARK strobe: a write to the fabric's strobe register toggles Pmod J13 pin 1 (GPIO24);
// a logic analyzer times the edges (tools/la_fps.py). FRAME_MARK=1: once per I_FinishUpdate. FRAME_MARK=2: also
// at the entry and exit of each frame phase (PHASE_CALL, tools/phase_marks.py), to bisect silicon-vs-rvsim cycles.
// Value 0: ADDR[22] is also the icache_fb control bit, where W[0]=1 invalidates the cache.
// Each use of frame_strobe() is its own store (always_inline): rvsim -M logs the pc of every strobe store.
#ifndef ENGINE_FRAME_MARK_H
#define ENGINE_FRAME_MARK_H

#include <stdint.h>

#include "greyhound_v1.h"

#define FRAME_MARK_OFFSET 0x400004UL
#define FRAME_MARK_VALUE  0U

// FRAME_MARK=2: a fixed busy wait after every strobe keeps consecutive toggles >= 64 cycles (2.5 us at 25 MHz) apart,
// so a 10 MHz logic analyzer never merges two edges. rdcycle loops are cycle-exact in rvsim and on silicon.
// Level 2 (=3): 175 cycles = 7 us. =4 (a pair per thinker call, ~1700 strobes per frame) keeps 64 to bound the overhead.
#if FRAME_MARK == 3
#define FRAME_MARK_SPACER_CYCLES 175U
#else
#define FRAME_MARK_SPACER_CYCLES 64U
#endif

static inline __attribute__((always_inline)) void frame_strobe(void)
{
    *(volatile uint32_t *)(FABRIC_BASE + FRAME_MARK_OFFSET) = FRAME_MARK_VALUE;
#if FRAME_MARK >= 2
    uint32_t t0, now;
    __asm__ volatile("rdcycle %0" : "=r"(t0));
    do
        __asm__ volatile("rdcycle %0" : "=r"(now));
    while (now - t0 < FRAME_MARK_SPACER_CYCLES);
#endif
}

// Named labels before each strobe store (phase_<fn>_enter/exit_<n>): after LTO inlining every site sits in
// D_DoomMain, and the decoder (pc -> symbol via nm) needs the site name.
#define PHASE_LABEL(fn, tag) __asm__ volatile("phase_" #fn "_" #tag "_%=:" ::)

#define PHASE_CALL(fn, call)        \
    do {                            \
        PHASE_LABEL(fn, enter);     \
        frame_strobe();             \
        call;                       \
        PHASE_LABEL(fn, exit);      \
        frame_strobe();             \
    } while (0)

#endif
