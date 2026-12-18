// SPDX-License-Identifier: Apache-2.0
// i_input.c - DI-OWAS Doom input over UART0 RX (DOOM_INPUT=1): terminal keys and SNES pad packets, both at once.
//
// The RX interrupt (../uart_input.c, shared with Wolf3D) collects the terminal bytes and decodes the pad packets into
// a queue of button-state changes; I_InputTic (per I_StartTic) turns both into key events, pad changes replayed in
// order (presses during stalls such as wipes and level loads are neither lost nor merged). Two sources:
// - Terminal keys (ASCII + ANSI escape sequences, all bytes < 0x80). No key-up from a terminal: a key counts as
//   released at the next tic poll, movement keys only after 0.55 s without autorepeat.
// - PAD_UART packets from the host pad script (fast_run.py --pad): A5 mask_lo mask_hi crc8 (poly 0x07 over lo, hi),
//   mask_hi upper nibble 0, 1 = pressed; sent on every change + 20 Hz keepalive; no valid packet for 200 ms ->
//   all released. Protocol common/pad_proto.h (PAD_UART.md), button map common/doom/pad_doom.c (as on Greyhound).
// Both sources go through a per-key press count, so the same game key held on the pad and the keyboard is only
// released when both let go.
#include <stdint.h>
#include <stdio.h>

#include "doomdef.h"
#include "doomstat.h"
#include "d_event.h"
#include "d_main.h"
#include "d_player.h"
#include "d_items.h"

#include "owas_doom.h"
#include "i_input.h"
#include "../gamemenu/menu_return.h"
#include "pad_proto.h"        // common/: button bits
#include "../uart_input.h"     // RX interrupt: terminal bytes + decoded pad states
#include "doom/pad_doom.h"     // common/: the button map, shared with Greyhound

#if DOOM_INPUT

#ifndef DOOM_INPUT_LOG
#define DOOM_INPUT_LOG 0   // 1: "K <gametic> <d|u> <key>" per key event, "P <gametic> <mask>" per pad change
#endif

#define HOLD_CYC  (F_CPU / 100U * 55U)   // 0.55 s: covers the terminal's autorepeat delay
#define ESC_CYC   (F_CPU / 50U)          // 20 ms: lone ESC (not the start of an escape sequence)
#define PAD_TIMEOUT_CYC (F_CPU / 5U)     // 200 ms without a valid pad packet -> all released
#define MAX_HELD  8

extern boolean menuactive;
extern int messageToPrint;
extern boolean messageNeedsInput;
extern int key_right, key_left, key_up, key_down;
extern int key_strafeleft, key_straferight, key_fire, key_use, key_speed;

// ---------------------------------------------------------------- pad decoder (interrupt context)
void I_InputInit(void)
{
    uin_init();
}

// ---------------------------------------------------------------- shared key state
static uint8_t key_count[256];   // sources holding the key down (keyboard, pad)

static void post(evtype_t type, int key)
{
    event_t ev;
    ev.type = type;
    ev.data1 = key;
    ev.data2 = ev.data3 = 0;
    D_PostEvent(&ev);
#if DOOM_INPUT_LOG
    printf("K %d %c %d\n", gametic, type == ev_keydown ? 'd' : 'u', key);
#endif
}

static void src_down(int key)
{
    if (key_count[key & 0xFF]++ == 0)
        post(ev_keydown, key);
}

static void src_up(int key)
{
    if (key_count[key & 0xFF] && --key_count[key & 0xFF] == 0)
        post(ev_keyup, key);
}

// ---------------------------------------------------------------- terminal keys
static struct { int key; uint32_t until; } held[MAX_HELD];
static int n_held;

static void key_press(int key, uint32_t now)
{
    int move = !menuactive && (key == KEY_UPARROW || key == KEY_DOWNARROW || key == KEY_LEFTARROW ||
                               key == KEY_RIGHTARROW || key == ',' || key == '.' || key == KEY_RCTRL);
    uint32_t until = now + (move ? HOLD_CYC : 1U);
    for (int i = 0; i < n_held; i++)
        if (held[i].key == key) {   // autorepeat of a held key
            held[i].until = until;
            return;
        }
    if (n_held == MAX_HELD)
        return;
    held[n_held].key = key;
    held[n_held].until = until;
    n_held++;
    src_down(key);
}

// ASCII from the terminal -> Doom key
static int map_ascii(int c)
{
    if (c == '\r' || c == '\n') return KEY_ENTER;
    if (c == 8 || c == 127) return KEY_BACKSPACE;
    if (c == '\t') return KEY_TAB;
    if (c >= 'A' && c <= 'Z') return c - 'A' + 'a';
    if (c == 'x' && !menuactive) return KEY_RCTRL;   // fire (a terminal cannot send Ctrl alone)
    if (c < ' ' || c > '~') return 0;
    return c;
}

// escape sequences: ESC [ A..D arrows, ESC [ n ~ F-keys, ESC O P..S F1..F4
static int fkey_csi(int n)
{
    switch (n) {
    case 11: return KEY_F1;  case 12: return KEY_F2;  case 13: return KEY_F3;  case 14: return KEY_F4;
    case 15: return KEY_F5;  case 17: return KEY_F6;  case 18: return KEY_F7;  case 19: return KEY_F8;
    case 20: return KEY_F9;  case 21: return KEY_F10; case 23: return KEY_F11; case 24: owas_exit_to_menu(); return KEY_F12;   // F12: back to the game menu
    default: return 0;
    }
}

static int arrow(int c)
{
    switch (c) {
    case 'A': return KEY_UPARROW;    case 'B': return KEY_DOWNARROW;
    case 'C': return KEY_RIGHTARROW; case 'D': return KEY_LEFTARROW;
    default: return 0;
    }
}

static int kb_state, kb_num;

static void kb_byte(int c, uint32_t now)
{
    int key = 0;
    switch (kb_state) {
    case 0:
        if (c == 27) { kb_state = 1; return; }
        key = map_ascii(c);
        break;
    case 1:
        if (c == '[') { kb_state = 2; kb_num = 0; return; }
        if (c == 'O') { kb_state = 3; return; }
        key_press(KEY_ESCAPE, now);   // ESC followed by a normal key
        kb_state = (c == 27) ? 1 : 0;
        key = (c == 27) ? 0 : map_ascii(c);
        break;
    case 2:
        if (c >= '0' && c <= '9') { kb_num = kb_num * 10 + c - '0'; return; }
        if (c == ';' || c == '?') return;
        key = (c == '~') ? fkey_csi(kb_num) : arrow(c);
        kb_state = 0;
        break;
    default:   // 3: ESC O x
        key = (c >= 'P' && c <= 'S') ? KEY_F1 + c - 'P' : arrow(c);
        kb_state = 0;
        break;
    }
    if (key)
        key_press(key, now);
}

// ---------------------------------------------------------------- pad: key mapping (decoder: see receive)
static uint16_t pad_prev;
static int pad_held[PAD_BUTTONS]; // key sent on press, released with it


static uint16_t pad_defer;   // released in the last batch right after its press: key-up at this poll

static void pad_button(unsigned i, int down)
{
    if (down) {
        pad_held[i] = pad_doom_key(1U << i);
        if (pad_held[i])
            src_down(pad_held[i]);
    } else if (pad_held[i]) {
        src_up(pad_held[i]);
        pad_held[i] = 0;
    }
}

// replay the queued state changes in order (each tap = its own press); a release that follows a press of the
// same batch and is the button's last change is deferred to the next poll, so the game sees it for >= 1 tic
static void pad_update(uint32_t now)
{
    uint16_t q[UIN_PQ_SIZE + 1];
    int n = uin_pad_take(q, now, PAD_TIMEOUT_CYC);

    for (int i = 0; i < PAD_BUTTONS; i++)
        if (pad_defer & (1U << i))
            pad_button(i, 0);
    pad_prev &= ~pad_defer;
    pad_defer = 0;

    uint16_t fresh = 0;
    for (int k = 0; k < n; k++) {
        uint16_t m = q[k], up = pad_prev & ~m & ~pad_defer, down = m & ~pad_prev;
#if DOOM_INPUT_LOG
        printf("P %d %04x\n", gametic, (unsigned)m);
#endif
        for (int i = 0; i < PAD_BUTTONS; i++) {
            unsigned b = 1U << i;
            if (!(up & b))
                continue;
            int later = 0;
            for (int j = k + 1; j < n; j++)
                later |= (q[j] & b) != 0;
            if ((fresh & b) && !later)
                pad_defer |= b;
            else
                pad_button(i, 0);
        }
        for (int i = 0; i < PAD_BUTTONS; i++)
            if (down & (1U << i)) {
                pad_button(i, 1);
                fresh |= 1U << i;
            }
        pad_prev = m | pad_defer;
    }
}

// ---------------------------------------------------------------- per tic
void I_InputTic(void)
{
    uint32_t now = (uint32_t)cpu_cycles();

    // keyboard: release keys whose time is up (a new key survives at least until the next call)
    for (int i = 0; i < n_held;)
        if ((int32_t)(now - held[i].until) > 0) {
            src_up(held[i].key);
            held[i] = held[--n_held];
        } else
            i++;

    for (int c; (c = uin_key_byte()) >= 0;)
        kb_byte(c, now);
    if (kb_state == 1 && now - uin_rx_last() > ESC_CYC) {   // lone ESC
        key_press(KEY_ESCAPE, now);
        kb_state = 0;
    }
    pad_update(now);
}

#endif
