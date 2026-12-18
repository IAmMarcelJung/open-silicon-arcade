// SPDX-License-Identifier: Apache-2.0
// pad_doom.c — the Doom pad button map of every platform (pad_doom.h).
#include "doomdef.h"
#include "doomstat.h"
#include "d_player.h"
#include "d_items.h"
#include "pad_proto.h"
#include "doom/pad_doom.h"

#define SLOT_KEY_BASE '1'
#define SLOTS         wp_chainsaw        // keys 1..7 = fist..bfg; slot 0 = fist / chainsaw
#define AUTOMAP_KEY   KEY_TAB            // am_map.c AM_STARTKEY / AM_ENDKEY
#define YES_KEY       'y'
#define NO_KEY_PROMPT 'n'

extern int key_right, key_left, key_up, key_down;
extern int key_strafeleft, key_straferight, key_fire, key_use, key_speed;
extern int messageToPrint;
extern boolean messageNeedsInput;

static int slot_of(weapontype_t w)
{
    return w == wp_chainsaw ? wp_fist : (int)w;
}

static boolean slot_usable(const player_t *p, int s)
{
    if (s == wp_fist)
        return true;
    if (!p->weaponowned[s] || (gamemode == shareware && (s == wp_plasma || s == wp_bfg)))
        return false;
    ammotype_t a = weaponinfo[s].ammo;
    return a == am_noammo || p->ammo[a] > 0;
}

// X: key '1'..'7' of the next usable weapon slot (slot 1 = fist / chainsaw)
static int next_weapon_key(void)
{
    const player_t *p = &players[consoleplayer];
    int cur = slot_of(p->pendingweapon != wp_nochange ? p->pendingweapon : p->readyweapon);
    for (int i = 1; i < SLOTS; i++) {
        int s = (cur + i) % SLOTS;
        if (slot_usable(p, s))
            return SLOT_KEY_BASE + s;
    }
    return PAD_DOOM_NO_KEY;
}

int pad_doom_key(unsigned b)
{
    if (messageToPrint && messageNeedsInput) {
        switch (b) {
        case PAD_A:     return YES_KEY;
        case PAD_B:     return NO_KEY_PROMPT;
        case PAD_START: return KEY_ESCAPE;
        default:        return PAD_DOOM_NO_KEY;
        }
    }
    if (menuactive) {
        switch (b) {
        case PAD_UP:    return KEY_UPARROW;
        case PAD_DOWN:  return KEY_DOWNARROW;
        case PAD_LEFT:  return KEY_LEFTARROW;
        case PAD_RIGHT: return KEY_RIGHTARROW;
        case PAD_A:     return KEY_ENTER;
        case PAD_B:     return KEY_BACKSPACE;
        case PAD_START: return KEY_ESCAPE;
        default:        return PAD_DOOM_NO_KEY;
        }
    }
    if (demoplayback || gamestate == GS_DEMOSCREEN)
        return b == PAD_START ? KEY_ESCAPE : PAD_DOOM_NO_KEY;
    switch (b) {
    case PAD_UP:     return key_up;
    case PAD_DOWN:   return key_down;
    case PAD_LEFT:   return key_left;
    case PAD_RIGHT:  return key_right;
    case PAD_A:      return key_fire;
    case PAD_B:      return key_use;
    case PAD_Y:      return key_speed;
    case PAD_L:      return key_strafeleft;
    case PAD_R:      return key_straferight;
    case PAD_X:      return gamestate == GS_LEVEL ? next_weapon_key() : PAD_DOOM_NO_KEY;
    case PAD_SELECT: return AUTOMAP_KEY;
    case PAD_START:  return KEY_ESCAPE;
    default:         return PAD_DOOM_NO_KEY;
    }
}
