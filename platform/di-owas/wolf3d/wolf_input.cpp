// SPDX-License-Identifier: Apache-2.0
// wolf_input.cpp - DI-OWAS Wolf3D input over UART0 RX (WOLF_INPUT=1): terminal keys and SNES pad packets, both
// at once. Receive path ../uart_input.c (shared with Doom), protocol common/pad_proto.h, pad button map
// common/wolf3d/pad_wolf.h (as on Greyhound).
//
// The RX interrupt collects key bytes and decodes pad packets into a queue of button-state changes. Wolf4SDL drains
// SDL_PollEvent in a loop
// (IN_ProcessEvents); the decoder runs once per such loop and produces SDL key events:
// - Terminal keys (ASCII + ANSI escape sequences): no key-up from a terminal, so a key counts as released at the
//   next event loop, movement keys only after 0.55 s without autorepeat.
// - PAD_UART packets (fast_run.py --pad / doom_play.py): A5 mask_lo mask_hi crc8 (poly 0x07 over lo, hi); no
//   valid packet for 200 ms -> all released. A release in the same batch as its press is deferred to the next
//   loop, so the game sees every tap for at least one poll.
// Both sources count presses per key, so a key held on both is released only when both let go.
#include <stdint.h>
#include <stdio.h>

#include "owas_wolf.h"
#include "wolf_input.h"
#include "../gamemenu/menu_return.h"
#include "../uart_input.h"
#include "wolf3d/pad_wolf.h"   // common/: pad_proto.h bits + the button map

#if WOLF_INPUT

#define HOLD_CYC  (F_CPU / 100U * 55U)   // 0.55 s: covers the terminal's autorepeat delay
#define ESC_CYC   (F_CPU / 50U)          // 20 ms: lone ESC (not the start of an escape sequence)
#define PAD_TIMEOUT_CYC (F_CPU / 5U)     // 200 ms without a valid pad packet -> all released
#define MAX_HELD  8
#define EVQ_SIZE  64U                    // power of two

void wi_init(void)
{
    uin_init();
}

bool wi_active(void) { return uin_seen(); }

// ---------------------------------------------------------------- event queue + shared key state
static struct { uint16_t sym; bool down; } evq[EVQ_SIZE];
static unsigned evq_head, evq_tail;
static uint8_t key_count[SDLK_LAST];   // sources holding the key down (keyboard, pad)

#ifndef WOLF_INPUT_LOG
#define WOLF_INPUT_LOG 0   // 1: "K <frame> <d|u> <sym>" per key event
#endif
extern "C" volatile uint32_t gametic;   // sdl_shim.cpp: shown frames

static void post(SDLKey sym, bool down)
{
#if WOLF_INPUT_LOG
    printf("K %lu %c %d\n", (unsigned long)gametic, down ? 'd' : 'u', (int)sym);
#endif
    if (evq_tail - evq_head == EVQ_SIZE)
        return;
    evq[evq_tail % EVQ_SIZE].sym = (uint16_t)sym;
    evq[evq_tail % EVQ_SIZE].down = down;
    evq_tail++;
}

static void src_down(SDLKey k)
{
    if (k > SDLK_UNKNOWN && k < SDLK_LAST && key_count[k]++ == 0)
        post(k, true);
}

static void src_up(SDLKey k)
{
    if (k > SDLK_UNKNOWN && k < SDLK_LAST && key_count[k] && --key_count[k] == 0)
        post(k, false);
}

// ---------------------------------------------------------------- terminal keys
static struct { SDLKey key; uint32_t until; uint32_t loop; } held[MAX_HELD];
static int n_held;
static uint32_t loop_no;   // decoder runs (one per IN_ProcessEvents loop)

extern bool ctrlpanel_active;   // wl_menu.cpp (CTRLPANEL_FLAG=1): control panel open

static bool is_move(SDLKey k)
{
    if(ctrlpanel_active)
        return false;
    return k == SDLK_UP || k == SDLK_DOWN || k == SDLK_LEFT || k == SDLK_RIGHT || k == SDLK_PAGEUP ||
           k == SDLK_PAGEDOWN || k == SDLK_LCTRL;
}

static void key_press(SDLKey key, uint32_t now)
{
    uint32_t until = now + (is_move(key) ? HOLD_CYC : 0U);
    for (int i = 0; i < n_held; i++)
        if (held[i].key == key) {   // autorepeat of a held key
            held[i].until = until;
            return;
        }
    if (n_held == MAX_HELD)
        return;
    held[n_held].key = key;
    held[n_held].until = until;
    held[n_held].loop = loop_no;
    n_held++;
    src_down(key);
}

// ASCII from the terminal -> SDL key. x = fire, , . = strafe (a terminal cannot send Ctrl/Alt alone).
static SDLKey map_ascii(int c)
{
    if (c == '\r' || c == '\n') return SDLK_RETURN;
    if (c == 8 || c == 127) return SDLK_BACKSPACE;
    if (c == '\t') return SDLK_TAB;
    if (c == ' ') return SDLK_SPACE;
    if (c == 'x') return SDLK_LCTRL;
    if (c == ',') return SDLK_PAGEUP;
    if (c == '.') return SDLK_PAGEDOWN;
    if (c >= 'A' && c <= 'Z') return (SDLKey)(c - 'A' + 'a');
    if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9')) return (SDLKey)c;
    return SDLK_UNKNOWN;
}

// escape sequences: ESC [ A..D arrows, ESC [ n ~ F-keys, ESC O P..S F1..F4
static SDLKey fkey_csi(int n)
{
    switch (n) {
    case 11: return SDLK_F1;  case 12: return SDLK_F2;  case 13: return SDLK_F3;  case 14: return SDLK_F4;
    case 15: return SDLK_F5;  case 17: return SDLK_F6;  case 18: return SDLK_F7;  case 19: return SDLK_F8;
    case 20: return SDLK_F9;  case 21: return SDLK_F10; case 23: return SDLK_F11; case 24: owas_exit_to_menu(); return SDLK_F12;   // F12: back to the game menu
    default: return SDLK_UNKNOWN;
    }
}

static SDLKey arrow(int c)
{
    switch (c) {
    case 'A': return SDLK_UP;    case 'B': return SDLK_DOWN;
    case 'C': return SDLK_RIGHT; case 'D': return SDLK_LEFT;
    default: return SDLK_UNKNOWN;
    }
}

static int kb_state, kb_num;

static void kb_byte(int c, uint32_t now)
{
    SDLKey key = SDLK_UNKNOWN;
    switch (kb_state) {
    case 0:
        if (c == 27) { kb_state = 1; return; }
        key = map_ascii(c);
        break;
    case 1:
        if (c == '[') { kb_state = 2; kb_num = 0; return; }
        if (c == 'O') { kb_state = 3; return; }
        key_press(SDLK_ESCAPE, now);   // ESC followed by a normal key
        kb_state = (c == 27) ? 1 : 0;
        key = (c == 27) ? SDLK_UNKNOWN : map_ascii(c);
        break;
    case 2:
        if (c >= '0' && c <= '9') { kb_num = kb_num * 10 + c - '0'; return; }
        if (c == ';' || c == '?') return;
        key = (c == '~') ? fkey_csi(kb_num) : arrow(c);
        kb_state = 0;
        break;
    default:   // 3: ESC O x
        key = (c >= 'P' && c <= 'S') ? (SDLKey)(SDLK_F1 + c - 'P') : arrow(c);
        kb_state = 0;
        break;
    }
    if (key != SDLK_UNKNOWN)
        key_press(key, now);
}

// ---------------------------------------------------------------- pad: key mapping (common/wolf3d/pad_wolf.h)
static uint16_t pad_prev;
static uint16_t pad_defer;   // released in the last batch right after its press: key-up at this loop

static void pad_button(unsigned i, bool down)
{
    for (int k = 0; k < PAD_WOLF_SYMS && pad_wolf_syms[i][k] != SDLK_UNKNOWN; k++)
        if (down)
            src_down(pad_wolf_syms[i][k]);
        else
            src_up(pad_wolf_syms[i][k]);
}

static void pad_update(uint32_t now)
{
    uint16_t q[UIN_PQ_SIZE + 1];
    int n = uin_pad_take(q, now, PAD_TIMEOUT_CYC);

    for (int i = 0; i < PAD_BUTTONS; i++)
        if (pad_defer & (1U << i))
            pad_button(i, false);
    pad_prev &= ~pad_defer;
    pad_defer = 0;

    uint16_t fresh = 0;
    for (int k = 0; k < n; k++) {
        uint16_t m = q[k], up = pad_prev & ~m, down = m & ~pad_prev;
        for (int i = 0; i < PAD_BUTTONS; i++) {
            unsigned b = 1U << i;
            if (!(up & b))
                continue;
            bool later = false;
            for (int j = k + 1; j < n; j++)
                later |= (q[j] & b) != 0;
            if ((fresh & b) && !later)
                pad_defer |= b;
            else
                pad_button(i, false);
        }
        for (int i = 0; i < PAD_BUTTONS; i++)
            if (down & (1U << i)) {
                pad_button(i, true);
                fresh |= 1U << i;
            }
        pad_prev = m | pad_defer;
    }
}

// ---------------------------------------------------------------- per event loop
static void decode(void)
{
    uint32_t now = (uint32_t)cpu_cycles();
    loop_no++;
    // keyboard: release keys whose time is up (a key survives at least one whole event loop)
    for (int i = 0; i < n_held;)
        if (held[i].loop != loop_no - 1U && (int32_t)(now - held[i].until) > 0) {
            src_up(held[i].key);
            held[i] = held[--n_held];
        } else
            i++;
    for (int c; (c = uin_key_byte()) >= 0;)
        kb_byte(c, now);
    if (kb_state == 1 && now - uin_rx_last() > ESC_CYC) {   // lone ESC
        key_press(SDLK_ESCAPE, now);
        kb_state = 0;
    }
    pad_update(now);
}

// One decoder run per event loop: the call after a "none" starts a new loop.
static bool loop_open;

bool wi_poll(SDLKey *sym, bool *down)
{
    if (evq_head == evq_tail) {
        if (loop_open) {
            loop_open = false;
            return false;
        }
        decode();
        loop_open = true;
        if (evq_head == evq_tail) {
            loop_open = false;
            return false;
        }
    }
    *sym = (SDLKey)evq[evq_head % EVQ_SIZE].sym;
    *down = evq[evq_head % EVQ_SIZE].down;
    evq_head++;
    return true;
}

#endif   // WOLF_INPUT (uart_input.c keeps irq_handler for start.S either way)
