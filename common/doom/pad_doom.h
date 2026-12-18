// SPDX-License-Identifier: Apache-2.0
// pad_doom.h — the Doom pad button map of every platform (Greyhound i_pad.c, DI-OWAS i_input.c).
#ifndef COMMON_PAD_DOOM_H
#define COMMON_PAD_DOOM_H

#define PAD_DOOM_NO_KEY 0

// Doom key for pad button b (one PAD_* bit, pad_proto.h) in the current context, PAD_DOOM_NO_KEY for none.
// Game: D-pad move/turn, A fire, B use, Y run, L/R strafe, X next weapon, Select automap, Start menu.
// Menu: D-pad, A = Enter, B = back, Start = Esc. Prompt: A = yes, B = no, Start = Esc.
// Demo playback / demo screens: only Start (opens the menu), so attract and fps runs stay unaffected.
// Choose the key at press time and release the same key: a context switch mid-press leaves nothing stuck.
int pad_doom_key(unsigned b);

#endif
