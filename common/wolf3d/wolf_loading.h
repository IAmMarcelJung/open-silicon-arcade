// SPDX-License-Identifier: Apache-2.0
// wolf_loading.h — Wolf3D loading progress, shared by the platforms: from main until the sign-on screen is done
// (engine signon.cpp, FinishSignon), the init's data-file I/O and table math are the events, pct[i] (the platform's
// loading_pct.h, measured in its simulator) the progress after event i. Before the sign-on's first flip a platform
// hook shows it (the boot menu's loading screen), then the sign-on's logo grid fills gold (SignonProgress).
#ifndef COMMON_WOLF_LOADING_H
#define COMMON_WOLF_LOADING_H

#ifdef __cplusplus
extern "C" {
#endif

// What a flip is (wolf_loading_flip).
enum { WOLF_FLIP_FRAME = 0,      // a game frame, or the sign-on's first / last picture
       WOLF_FLIP_LOADING = 1,    // the sign-on's first picture while loading (profile builds mark only events)
       WOLF_FLIP_PROGRESS = 2 }; // an extra sign-on update from SignonProgress (not a frame of the game)

// From main: pct[n] table; first_event = events counted elsewhere before the first one here (the boot menu's
// console lines).
void wolf_loading_start(const unsigned char *pct, unsigned n, unsigned first_event);
// One event: a data file opened or read (libc backend). The table math wraps (ld --wrap=tan,atan,sinf) call it too.
void wolf_loading_event(void);
// Per SDL_Flip, before showing it.
int wolf_loading_flip(void);

// Platform hooks (weak, empty by default).
void wolf_loading_menu_step(unsigned pct);  // an event before the sign-on is up
void wolf_loading_signon_up(void);          // the sign-on replaced the menu's loading screen
void wolf_loading_mark(int idx);            // profile builds: loading start (idx first_event - 1) and each event
void wolf_loading_done(unsigned events);    // the sign-on is done; events = first_event + events counted here

#ifdef __cplusplus
}
#endif
#endif
