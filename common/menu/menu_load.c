// SPDX-License-Identifier: Apache-2.0
// menu_load.c — loading progress engine (menu_load.h).
#include "menu_load.h"

void menu_load_init(menu_load_t *l, menu_load_draw_t draw, menu_load_hook_t hook, const unsigned char *pct,
                    unsigned n)
{
    l->draw = draw;
    l->hook = hook;
    l->pct = pct;
    l->n = n;
    l->shown = 0;
    l->idx = -1;
}

void menu_load_to(menu_load_t *l, unsigned pct)
{
    if (pct > MENU_PCT_FULL)
        pct = MENU_PCT_FULL;
    if (pct <= l->shown)
        return;
    l->draw(l->shown, pct);
    l->shown = pct;
}

void menu_load_event(menu_load_t *l)
{
    l->idx++;
    if (l->hook)
        l->hook(l->idx);
    if (l->n)
        menu_load_to(l, l->pct[(unsigned)l->idx < l->n ? (unsigned)l->idx : l->n - 1]);
}
