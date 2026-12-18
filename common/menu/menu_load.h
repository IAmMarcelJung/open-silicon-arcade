// SPDX-License-Identifier: Apache-2.0
// menu_load.h — loading progress of every platform's menu (menu_load.c): the percent shown so far only grows; each
// increase draws the platform's fill from the old to the new percent (bar pixels, logo grid squares, ring dots:
// menu_cells). Event tables: pct[i] = the percent after event i (measured per game in a simulator), later events
// keep the last value.
#ifndef COMMON_MENU_LOAD_H
#define COMMON_MENU_LOAD_H

#ifdef __cplusplus
extern "C" {
#endif

#define MENU_PCT_FULL 100u

typedef void (*menu_load_draw_t)(unsigned from_pct, unsigned to_pct);
typedef void (*menu_load_hook_t)(int idx);

typedef struct {
    menu_load_draw_t     draw;
    menu_load_hook_t     hook;   // per event with its index, before the draw (NULL: none)
    const unsigned char *pct;    // event table (NULL / n = 0: events draw nothing)
    unsigned             n;
    unsigned             shown;  // percent drawn so far
    int                  idx;    // last event, -1 before the first
} menu_load_t;

// Filled cells of n at pct: cell k is filled once pct reaches (k + 1) / n.
static inline unsigned menu_cells(unsigned pct, unsigned n)
{
    return n * pct / MENU_PCT_FULL;
}

void menu_load_init(menu_load_t *l, menu_load_draw_t draw, menu_load_hook_t hook, const unsigned char *pct,
                    unsigned n);
// Draw up to pct (clamped to 100; no-op unless it grows).
void menu_load_to(menu_load_t *l, unsigned pct);
// One event: hook, then the table's percent.
void menu_load_event(menu_load_t *l);

#ifdef __cplusplus
}
#endif
#endif
