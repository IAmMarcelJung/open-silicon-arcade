// SPDX-License-Identifier: Apache-2.0
// wolf_loading.cpp — Wolf3D loading progress shared by the platforms (wolf_loading.h).
#include "wolf_loading.h"

bool SignonUp(void);                     // engine signon.cpp
void SignonProgress(unsigned pct);

static const unsigned char *load_pct;
static unsigned load_n, load_first, load_events;
static bool loading, signon_shown, in_progress;

extern "C" __attribute__((weak)) void wolf_loading_menu_step(unsigned pct) { (void)pct; }
extern "C" __attribute__((weak)) void wolf_loading_signon_up(void) {}
extern "C" __attribute__((weak)) void wolf_loading_mark(int idx) { (void)idx; }
extern "C" __attribute__((weak)) void wolf_loading_done(unsigned events) { (void)events; }

extern "C" void wolf_loading_start(const unsigned char *pct, unsigned n, unsigned first_event)
{
    load_pct = pct;
    load_n = n;
    load_first = first_event;
    loading = true;
    wolf_loading_mark((int)first_event - 1);
}

static unsigned current_pct(void)
{
    unsigned i = load_first + load_events - 1;
    return load_pct[i < load_n ? i : load_n - 1];
}

extern "C" void wolf_loading_event(void)
{
    if (!loading)
        return;
    load_events++;
    wolf_loading_mark((int)(load_first + load_events - 1));
    if (!signon_shown) {
        wolf_loading_menu_step(current_pct());
        return;
    }
    in_progress = true;
    SignonProgress(current_pct());
    in_progress = false;
}

// The init's table setup (BuildTables, CalcProjection: soft-float tan/atan/sinf, seconds at 25 MHz) does no I/O: one
// event per MATH_EVENT_EVERY calls.
#define MATH_EVENT_EVERY 16u
static unsigned math_calls;

static void math_event(void)
{
    if (loading && ++math_calls % MATH_EVENT_EVERY == 0)
        wolf_loading_event();
}

extern "C" double __real_tan(double x);
extern "C" double __real_atan(double x);
extern "C" float __real_sinf(float x);
extern "C" double __wrap_tan(double x) { math_event(); return __real_tan(x); }
extern "C" double __wrap_atan(double x) { math_event(); return __real_atan(x); }
extern "C" float __wrap_sinf(float x) { math_event(); return __real_sinf(x); }

// The first flip with the sign-on up ends the menu's loading screen, the one with the sign-on done ends the loading.
extern "C" int wolf_loading_flip(void)
{
    if (!loading)
        return WOLF_FLIP_FRAME;
    if (in_progress)
        return WOLF_FLIP_PROGRESS;
    if (!signon_shown && SignonUp()) {
        signon_shown = true;
        wolf_loading_signon_up();
    }
    if (!signon_shown || SignonUp())
        return WOLF_FLIP_LOADING;
    loading = false;
    wolf_loading_done(load_first + load_events);
    return WOLF_FLIP_FRAME;
}
