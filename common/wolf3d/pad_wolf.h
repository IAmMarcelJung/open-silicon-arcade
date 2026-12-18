// SPDX-License-Identifier: Apache-2.0
// pad_wolf.h — the Wolf3D pad button map of every platform (Greyhound sdl_shim.cpp PAD=1, DI-OWAS wolf_input.cpp):
// SDL keys per pad button, indexed by the button's bit number (pad_proto.h).
// D-pad = arrows, A = fire + menu select + "yes", B = use (doors), Y = run, X = "no", L/R = strafe
// (buttonscan, wl_play.cpp), Select = next weapon (bt_nextweapon), Start = Esc (menu / back).
#ifndef COMMON_PAD_WOLF_H
#define COMMON_PAD_WOLF_H

#include <SDL.h>
#include "pad_proto.h"

#define PAD_WOLF_SYMS 3u

static const SDLKey pad_wolf_syms[PAD_BUTTONS][PAD_WOLF_SYMS] = {
    { SDLK_SPACE },                          // B
    { SDLK_LSHIFT },                         // Y
    { SDLK_END },                            // Select
    { SDLK_ESCAPE },                         // Start
    { SDLK_UP }, { SDLK_DOWN }, { SDLK_LEFT }, { SDLK_RIGHT },
    { SDLK_LCTRL, SDLK_RETURN, SDLK_y },     // A
    { SDLK_n },                              // X
    { SDLK_PAGEUP },                         // L
    { SDLK_PAGEDOWN },                       // R
};

#endif
