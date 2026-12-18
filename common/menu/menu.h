// SPDX-License-Identifier: Apache-2.0
// menu.h — boot menu on the 160x120 fb: FABulous logo, game list, SNES pad (PAD_UART) or countdown.
#ifndef COMMON_MENU_H
#define COMMON_MENU_H

// Show the menu and return the chosen entry (0..n-1). D-pad up/down moves, A or Start picks. Without a press entry
// MENU_DEFAULT (default 0, selected first) starts after MENU_TIMEOUT_S (0 = wait); a press stops the countdown; after menu_mark_return() (the
// game's Quit) the menu waits for a press. A button still held from before (the Quit confirm) counts only after its
// release.
int menu_run(const char *const *names, int n);

// The menu screen with entry sel selected, no countdown: a game of a multi-game flash (MENU_EXT, the selector ran
// the menu) whose boot found another picture on the screen, before menu_loading_start.
void menu_show(const char *const *names, int n, int sel);

// Called by a game before it restarts through the reset vector (Quit): the next menu_run waits, no countdown.
void menu_mark_return(void);

#if LOADING_ANIM
// Loading screen after the pick: the menu stays up, "STARTING <name>" and a bar replace the hint and countdown; with
// LOADING_GRID the logo's chip grid fills gold with it. The console text goes to UART only (fbcon sink): each '\n'
// or '.' it prints is one event, pct[i] (0..100) the bar after event i (the game's table, measured in rvsim; later
// events keep the last value). menu_loading_stop(): the screen console again (I_Error / trap reports).
void menu_loading_start(const char *name, const unsigned char *pct, unsigned n);
void menu_loading_stop(void);
// One event without console text (a game whose init prints little: hooks in its platform code).
void menu_loading_step(void);
// Per event with its index (weak, empty); LOADING_PROFILE builds strobe FRAME_MARK there to measure the table.
void menu_loading_event(int idx);
#endif

#endif
