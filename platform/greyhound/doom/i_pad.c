/*
 * i_pad.c — SNES pad (PAD_UART) -> Doom key events, PAD=1 builds only.
 *
 * Polled per tic from I_StartTic (no UART irq reaches the CPU). Key codes are chosen at press time
 * from the context (game / menu / y-n prompt) and the same code is released, so a context switch
 * mid-press never leaves a key stuck. A press shorter than one poll gap (pad_take_seen) still gives
 * one tic down, then up. During demo playback / the demo screens only Start passes (opens the menu),
 * so attract and fps runs stay unaffected.
 *
 * Game: D-pad move/turn, A fire, B use, Y run, L/R strafe, X next weapon, Select automap, Start menu.
 * Menu: D-pad, A = Enter, B = back, Start = Esc. Prompt: A = yes, B = no, Start = Esc.
 * Select + L / R (anywhere, ../common/CONFIG.md): sfx volume -1 / +1 (Options menu scale, not saved);
 * L/R are swallowed while Select is held and Select's own action fires on release only without them.
 */

#include <stdio.h>

#include "doomdef.h"
#include "doomstat.h"
#include "d_event.h"
#include "d_main.h"
#include "d_player.h"
#include "d_items.h"
#include "s_sound.h"
#include "sounds.h"

#include "pad_uart.h"
#include "doom/pad_doom.h"   // the button map, shared with DI-OWAS
#include "i_pad.h"

#if PAD_LOG
// PAD_LOG=1 (rvsim tests, tools/pad_script.py): UART TX lines
//   "E <ms> <gametic> <d|u> <key>" per event (ms: 32-bit cycles, wraps at ~170 s), "S <gametic> <gamestate> <demo> <menu>" on a state change,
//   "V <gametic> <sfx volume>" per Select+L/R step,
//   "G <gametic> <max poll gap ms> <polls> <packets> <bad> <overrun>" every PAD_LOG_TICS.
#include <EF_UART.h>
#include <soc.h>
#include "cpu.h"
#define PAD_LOG_TICS  (5 * TICRATE)
#define MS_PER_S      1000u
#define DEC_BASE      10u
#define U32_DIGITS    10u

static void log_putc(char c) { EF_UART_writeChar(UART0_BASE, c); }

static void log_u32(uint32_t v)
{
    char d[U32_DIGITS];
    unsigned n = 0;
    do {
        d[n++] = (char)('0' + v % DEC_BASE);
        v /= DEC_BASE;
    } while (v);
    while (n)
        log_putc(d[--n]);
}

static void log_line(char tag, const uint32_t *v, unsigned n)
{
    log_putc(tag);
    for (unsigned i = 0; i < n; i++) {
        log_putc(' ');
        log_u32(v[i]);
    }
    log_putc('\n');
}
#endif

#define NO_KEY        PAD_DOOM_NO_KEY

static uint16_t prev;              // buttons with an event down (incl. taps from the last poll)
static int held[PAD_BUTTONS];      // key sent on press, released with it
static int sel_key = NO_KEY;       // Select's action key, down for one poll after the release
static boolean sel_chord;          // L/R pressed since Select went down

#define VOL_STEP      1
#define SFX_VOL_TOP   15           // Options menu range 0..15
#define VOL_MSG_LEN   20
extern int snd_SfxVolume;

// Select + L/R: one volume step, the menu's slider sound as feedback, a message in a level.
static void volume_step(int d)
{
    static char msg[VOL_MSG_LEN];
    int v = snd_SfxVolume + d;
    S_SetSfxVolume(v < 0 ? 0 : v > SFX_VOL_TOP ? SFX_VOL_TOP : v);
    S_StartSound(NULL, sfx_stnmov);
#if PAD_LOG
    uint32_t lv[] = {(uint32_t)gametic, (uint32_t)snd_SfxVolume};
    log_line('V', lv, sizeof lv / sizeof lv[0]);
#endif
    if (gamestate == GS_LEVEL) {
        snprintf(msg, sizeof msg, "SFX VOLUME %d", snd_SfxVolume);
        players[consoleplayer].message = msg;
    }
}

static void post(evtype_t type, int key)
{
    event_t ev = {.type = type, .data1 = key};
    D_PostEvent(&ev);
#if PAD_LOG
    log_putc('E');
    log_putc(' ');
    log_u32(cpu_cycles() / (F_CPU / MS_PER_S));
    log_putc(' ');
    log_u32((uint32_t)gametic);
    log_putc(' ');
    log_putc(type == ev_keydown ? 'd' : 'u');
    log_putc(' ');
    log_u32((uint32_t)key);
    log_putc('\n');
#endif
}

#if PAD_LOG
static void log_tic(void)
{
    static uint32_t last, gap_max, polls, state_prev = UINT32_MAX;
    static int next_tic;
    uint32_t now = cpu_cycles();
    if (polls++ && now - last > gap_max)
        gap_max = now - last;
    last = now;
    uint32_t st = (uint32_t)gamestate << 2 | (uint32_t)!!demoplayback << 1 | (uint32_t)!!menuactive;
    if (st != state_prev) {
        uint32_t v[] = {(uint32_t)gametic, (uint32_t)gamestate, (uint32_t)!!demoplayback, (uint32_t)!!menuactive};
        log_line('S', v, sizeof v / sizeof v[0]);
        state_prev = st;
    }
    if (gametic >= next_tic) {
        const pad_errors_t *e = pad_errors();
        uint32_t v[] = {(uint32_t)gametic, gap_max / (F_CPU / MS_PER_S), polls, e->packets, e->bad, e->overrun};
        log_line('G', v, sizeof v / sizeof v[0]);
        next_tic = gametic + PAD_LOG_TICS;
        gap_max = 0;
    }
}
#endif

void I_PadInit(void)
{
    pad_init();
}

static void pad_events(uint16_t now, uint16_t seen) __attribute__((noinline));

// Per tic: poll, then events only on a change. Most tics change nothing; the event code (cold, from flash) stays
// out of the per-tic path (was 0.5 % of all cycles on the fr8 image).
void I_PadTic(void)
{
#if PAD_LOG
    log_tic();
#endif
    pad_poll();
    uint16_t now = pad_state();
    uint16_t seen = pad_take_seen();
    if (now == prev && !(seen & ~now) && sel_key == NO_KEY)
        return;                        // no press, release or tap since the last poll
    pad_events(now, seen);
}

static void pad_events(uint16_t now, uint16_t seen)
{
    uint16_t taps = seen & ~now & ~prev;   // pressed and released between two polls
    uint16_t down = (now | taps) & ~prev;
    uint16_t up = prev & ~now;
    if (sel_key != NO_KEY) {           // Select's action: down last poll, up now
        post(ev_keyup, sel_key);
        sel_key = NO_KEY;
    }
    if (down & PAD_SELECT)
        sel_chord = false;
    if ((now | taps | up) & PAD_SELECT) {   // Select held, tapped or just released: L/R = volume
        if (down & PAD_L)
            volume_step(-VOL_STEP);
        if (down & PAD_R)
            volume_step(VOL_STEP);
        sel_chord |= (down & (PAD_L | PAD_R)) != 0;
        down &= ~(PAD_L | PAD_R);
    }
    if (((up | taps) & PAD_SELECT) && !sel_chord) {
        sel_key = pad_doom_key(PAD_SELECT);
        if (sel_key != NO_KEY)
            post(ev_keydown, sel_key);
    }
    down &= ~PAD_SELECT;
    up &= ~PAD_SELECT;
    for (unsigned i = 0; i < PAD_BUTTONS; i++) {
        unsigned b = 1u << i;
        if ((up & b) && held[i] != NO_KEY) {
            post(ev_keyup, held[i]);
            held[i] = NO_KEY;
        }
        if (down & b) {
            held[i] = pad_doom_key(b);
            if (held[i] != NO_KEY)
                post(ev_keydown, held[i]);
        }
    }
    prev = now | taps;   // taps go up at the next poll
}
