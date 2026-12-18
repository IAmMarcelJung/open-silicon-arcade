// SPDX-License-Identifier: Apache-2.0
// menu_core.c — game menu logic of every platform (menu_core.h). No stdio: the selectors have no newlib I/O.
#include "menu_core.h"

#define NUM_GAP     2           // spaces between number and name
#define DEC_BASE    10u
#define DEC_DIGITS  10          // digits of a 32-bit unsigned
#define COUNT_IN    " IN "
#define COUNT_UNIT  " S"

typedef struct {
    char *p, *end;              // end = last byte, kept for the NUL
} line_t;

static void put_str(line_t *l, const char *s, unsigned max)
{
    while (*s && max-- && l->p < l->end)
        *l->p++ = *s++;
}

static void put_uint(line_t *l, unsigned v)
{
    char t[DEC_DIGITS];
    int n = 0;
    do
        t[n++] = (char)('0' + v % DEC_BASE);
    while (v /= DEC_BASE);
    while (n && l->p < l->end)
        *l->p++ = t[--n];
}

static line_t line_begin(char *buf)
{
    line_t l = {buf, buf + MENU_LINE_MAX - 1};
    return l;
}

void menu_core_line(char *buf, const char *prefix, const char *name)
{
    line_t l = line_begin(buf);
    put_str(&l, prefix, MENU_LINE_MAX);
    put_str(&l, name, MENU_NAME_MAX);
    *l.p = '\0';
}

static void list(const char *const *names, int n, int sel)
{
    int rows = menu_be_rows();
    int top = sel < rows ? 0 : sel - rows + 1;
    for (int r = 0; r < rows; r++) {
        int i = top + r;
        if (i >= n) {
            menu_be_row(r, 0, 0);
            continue;
        }
        char buf[MENU_LINE_MAX];
        line_t l = line_begin(buf);
        put_uint(&l, (unsigned)i + 1);
        put_str(&l, "  ", NUM_GAP);
        put_str(&l, names[i], MENU_NAME_MAX);
        *l.p = '\0';
        menu_be_row(r, buf, i == sel);
    }
    menu_be_listed(names, n, sel);
}

static void countdown(const char *name, unsigned left)
{
    char buf[MENU_LINE_MAX];
    line_t l = line_begin(buf);
    if (left) {
        put_str(&l, name, MENU_NAME_MAX);
        put_str(&l, COUNT_IN, MENU_LINE_MAX);
        put_uint(&l, left);
        put_str(&l, COUNT_UNIT, MENU_LINE_MAX);
    }
    *l.p = '\0';
    menu_be_status(buf);
}

void menu_core_show(const char *const *names, int n, int sel)
{
    menu_be_screen();
    list(names, n, sel);
}

int menu_core_run(const char *const *names, int n, int def, unsigned wait_s)
{
    int sel = def;
    menu_core_show(names, n, sel);
    unsigned shown = wait_s;
    countdown(names[def], shown);
    menu_be_input_start();
    for (;;) {
        int e = menu_be_event();
        if (e != MENU_EV_NONE) {
            if (e == MENU_EV_PICK)
                return sel;
            if (e >= MENU_EV_ENTRY && e - MENU_EV_ENTRY < n) {
                sel = e - MENU_EV_ENTRY;
                list(names, n, sel);
                return sel;
            }
            if (e == MENU_EV_UP || e == MENU_EV_DOWN) {
                sel = (sel + (e == MENU_EV_DOWN ? 1 : n - 1)) % n;
                list(names, n, sel);
            }
            if (wait_s) {
                wait_s = 0;
                countdown(names[def], 0);
            }
        }
        if (wait_s) {
            unsigned s = menu_be_seconds();
            if (s >= wait_s)
                return def;
            if (wait_s - s != shown)
                countdown(names[def], shown = wait_s - s);
        }
    }
}
