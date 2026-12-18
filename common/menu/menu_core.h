// SPDX-License-Identifier: Apache-2.0
// menu_core.h — the game menu of every platform: game list, selection, countdown, input events (menu_core.c).
// The platform backend draws and reads the input (menu_be_* below); layout in its own cells.
#ifndef COMMON_MENU_CORE_H
#define COMMON_MENU_CORE_H

#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

// Input events (menu_be_event).
enum {
    MENU_EV_NONE = 0,
    MENU_EV_UP,                 // previous entry (wraps)
    MENU_EV_DOWN,               // next entry (wraps)
    MENU_EV_PICK,               // start the selected entry
    MENU_EV_OTHER,              // any other press: stops the countdown only
    MENU_EV_ENTRY,              // + i: select entry i and start it (number keys)
};

#define MENU_LINE_MAX 32        // list / status line buffer incl. NUL
#define MENU_NAME_MAX 16        // shown characters of a name

// Show the menu with def selected and return the chosen entry (0..n-1). wait_s > 0: entry def starts after
// wait_s seconds without a press ("<NAME> IN <n> S" on the status line); 0 = wait for a choice.
int menu_core_run(const char *const *names, int n, int def, unsigned wait_s);
// The menu screen with entry sel selected (no countdown, no input).
void menu_core_show(const char *const *names, int n, int sel);
// prefix + name (at most MENU_NAME_MAX characters) into buf[MENU_LINE_MAX] (status lines: "STARTING DOOM").
void menu_core_line(char *buf, const char *prefix, const char *name);

// ── Backend (platform) ──
void menu_be_screen(void);                          // background, logo, title and hints: everything but the list
int menu_be_rows(void);                             // list rows on the screen (the list scrolls)
void menu_be_row(int r, const char *text, int sel); // list row r: text (NULL: empty row), sel = highlighted
void menu_be_listed(const char *const *names, int n, int sel);   // after each list draw (e.g. a UART copy)
void menu_be_status(const char *text);              // countdown line ("": blank)
void menu_be_input_start(void);                     // before the first event: held buttons count after release
int menu_be_event(void);                            // MENU_EV_*, MENU_EV_NONE if nothing new
unsigned menu_be_seconds(void);                     // whole seconds since menu_be_input_start

#ifdef __cplusplus
}
#endif
#endif
