// boot_select.c — multi-game flash: pick a game at reset, jump to its image (IMAGE_BASE + 0x80).
// SEL_MENU=1: loads the bitstream (or keeps it after a game's Quit, CFG_SKIP_SAME) and shows the FABulous menu
// (common/menu: COMBO_GAMES, D-pad + A/Start, countdown to SEL_DEFAULT; after a Quit it waits); then it hands the
// configured fabric to the game (fab_cfg_handoff_write), which skips its own load and continues this screen with its
// loading screen (MENU_EXT=1). SEL_MENU=0: runs from XIP with SRAM only (no PSRAM, no fabric): hold Start on the pad
// (PAD_UART) during the listen window -> SEL_ALT, else SEL_DEFAULT; each game loads its own bitstream.
#include <stdint.h>

#include "cpu.h"
#include "pad_uart.h"
#if SEL_MENU
#include "combo_games.h"
#include "fab_cfg.h"
#include "fb.h"
#include "fbcon.h"
#include "menu.h"
#endif

#define BOOT_OFFSET     0x80UL      // cv32e40x __boot_address relative to an image

typedef void (*entry_t)(void);

#if SEL_MENU
#include <stddef.h>

// No heap (8 KB SRAM): newlib's _sbrk is an ecall, which traps here (no syscall handler); malloc gets NULL instead.
void *_sbrk(ptrdiff_t incr)
{
    (void)incr;
    return (void *)-1;
}

static const char *const games[] = COMBO_GAMES;
#define GAMES ((int)(sizeof games / sizeof games[0]))

int main(void)
{
    fb_init();                      // CFG S after a game's Quit, else the full load (CFG K)
    if (!fab_cfg_kept() && !fb_selftest())
        cpu_sleep_forever();
    fbcon_init();
    // UART (and briefly the screen): K = loaded, S = kept. fbcon_printf: no newlib stdio (its write is an ecall,
    // and the selector has no syscall handler).
    fbcon_printf("SEL CFG %s TRIES %lu\n", fab_cfg_diag.log, (unsigned long)fab_cfg_diag.tries);
    int pick = menu_run(games, GAMES);
    fab_cfg_handoff_write();        // the game keeps the fabric: no reload, the menu stays on the screen
    uint32_t base = pick == COMBO_WOLF ? WOLF_BASE : DOOM_BASE;
    ((entry_t)(base + BOOT_OFFSET))();
    for (;;) {
    }
}
#else
#define MS_PER_S        1000UL
#define LISTEN_MS       400UL       // >= 2 pad timeouts: keepalive packets arrive every 50 ms
#define LISTEN_CYC      (F_CPU / MS_PER_S * LISTEN_MS)
#define SEL_BUTTON      PAD_START

int main(void)
{
    pad_init();
    uint32_t t0 = cpu_cycles();
    uint16_t seen = 0;
    while (cpu_cycles() - t0 < LISTEN_CYC) {
        pad_poll();
        seen |= pad_take_seen();
    }
    uint32_t base = (seen & SEL_BUTTON) ? SEL_ALT_BASE : SEL_DEFAULT_BASE;
    ((entry_t)(base + BOOT_OFFSET))();
    for (;;) {
    }
}
#endif
