// SPDX-License-Identifier: Apache-2.0
// DI-OWAS game menu: auto-booted by the NEORV32 bootloader from the SPI flash (offset 0). Lists the games of the
// flash directory (gamedir.h) on the VGA monitor (vga_soft, Tiny VGA / PmodVGA) and the UART console, lets the user
// pick one with terminal keys or the SNES pad (PAD_UART packets from the host, as in Doom/Wolf3D), copies it from
// the flash into the octal PSRAM, checks its CRC32 and jumps to it. List, selection and countdown: common/menu/menu_core.c
// (this file is its backend), progress fills: common/menu/menu_load.c.
// Keys: 1-8 pick and start, w/s or arrow keys move, Enter starts. Pad: up/down move, A or Start starts.
// The menu waits for a choice (AUTO_SEC > 0: autostart after that many seconds at power-on). It leaves a copy of itself
// in the PSRAM (resident.h): a game returns to it with pad Select + Start or key F12 (no timeout then).
#include <neorv32.h>
#include <string.h>
#include "../flash.h"
#include "../gamedir.h"
#include "../resident.h"
#include "../menu_progress.h"
#include "font8x16.h"   // common/menu
#include "menu_colours.h"   // common/menu: the colours of every platform's menu
#include "menu_core.h"      // common/menu
#include "menu_load.h"      // common/menu
#include "pad_proto.h"      // common

#define BAUD      19200
#define F_CPU     50000000ULL
#define AUTO_SEC  0      // > 0: at power-on the selected game starts after AUTO_SEC s without input (0 = wait)
#define CHUNK     4096U
#define PROGRESS_EVERY 0x1FFFFU   // copy progress (UART line, bar, ring) every 128 KB
#define ALL_HELD  0xFFFFU         // until the first release: a held button is no press
#define KEY_ESC   0x1B

// vga_soft (eFPGA slot 0)
#define REG32(a)          (*(volatile uint32_t *)(a))
#define MGR_SLOT0_CTRL    REG32(0xF0001004U)
#define SLOT_CTRL_PMOD_EN (1U << 3)
#define SLOT_CTRL_DECOUPLE 0x3U
#define VGA_CTRL          REG32(0xF1000000U)
#define VGA_FRAME_BASE    REG32(0xF1000004U)
#define VGA_PAL_BASE      REG32(0xF1000008U)
#define VGA_ID            REG32(0xF1000010U)
#define VGA_ID_VALUE      0x56474101U
#define W 320
#define H 200

// RGB222 colours (identity palette: index = R1 R0 G1 G0 B1 B0): menu_colours.h, as on the Greyhound boot menu
#define C_ERR_RGB 0xFF0000u
enum { C_BG = MENU_RGB222(MENU_RGB_BG), C_TITLE = MENU_RGB222(MENU_RGB_FG), C_TEXT = MENU_RGB222(MENU_RGB_FG),
       C_HINT = MENU_RGB222(MENU_RGB_FG), C_SEL_BG = MENU_RGB222(MENU_RGB_HI), C_SEL = MENU_RGB222(MENU_RGB_FG),
       C_STATUS = MENU_RGB222(MENU_RGB_HI), C_BAR_FRAME = MENU_RGB222(MENU_RGB_FG),
       C_ERR = MENU_RGB222(C_ERR_RGB) };
// screen layout (text rows of 16 px at y = 4 + 16 row): DI-OWAS banner from the flash (LOGO_ADDR) in rows 0-5,
// games from ROW_GAMES, then the hint, ROW_STATUS (countdown / LOADING / STARTING), ROW_BAR (bar, also filled by the
// games: menu_progress.h), ROW_HINT2 (in-game hint)
#define ROW_GAMES  6
#define ROW_STATUS 9
#define ROW_BAR    10
#define ROW_HINT2  11
#define MAX_SHOWN  2          // game rows between the banner and the status row (rows 6-7, hint in row 8)
#define LOGO_ADDR  0x020000U  // flash: "LOGO", u16 width, u16 height, RGB222 pixels (common/menu/mkimg.py + mkflash.py)
#define LOGO_MAGIC 0x4F474F4CU

extern const char reloader_start[], reloader_end[];
extern const char __crt0_copy_data_src_begin[], __crt0_copy_data_dst_begin[], __crt0_copy_data_dst_end[];

static gamedir_t dir;
static uint8_t buf[CHUNK] __attribute__((aligned(4)));
static uint8_t line[W] __attribute__((aligned(4)));
static int vga_on;
static volatile uint8_t *const fb = (volatile uint8_t *)MENU_FB;

// ------------------------------------------------------------------ resident copy
static int install_resident(void) {
  int returning = REG32(RES_MAGIC) == MENU_MAGIC;
  uint32_t len = (uint32_t)__crt0_copy_data_src_begin + (uint32_t)(__crt0_copy_data_dst_end - __crt0_copy_data_dst_begin);
  len = (len + 3U) & ~3U;
  memcpy((void *)RES_BASE, reloader_start, (size_t)(reloader_end - reloader_start));
  memcpy((void *)RES_IMAGE, (const void *)0, len);   // the menu image as the bootloader loaded it (rom part)
  REG32(RES_LEN) = len;
  REG32(RES_MAGIC) = MENU_MAGIC;
  return returning;
}

// ------------------------------------------------------------------ screen
static void fill_rows(int y0, int h, uint8_t c) {
  memset(line, c, W);
  for (int y = y0; y < y0 + h && y < H; y++) memcpy((void *)(fb + y * W), line, W);
}

// text in 8x16 cells: 40 columns x 12 rows (row r at y = 4 + 16 r)
static void text_row(int row, const char *s, uint8_t fg, uint8_t bg, int center) {
  if (!vga_on) return;
  int len = (int)strlen(s);
  if (len > W / 8) len = W / 8;
  int x0 = center ? (W - 8 * len) / 2 : 16;
  if (x0 + 8 * len > W) x0 = W - 8 * len;
  int y0 = 4 + 16 * row;
  for (int y = 0; y < 16; y++) {
    memset(line, bg, W);
    for (int i = 0; i < len; i++) {
      int c = (unsigned char)s[i];
      if (c < 32 || c > 126) c = '?';
      uint8_t bits = font8x16[(c - 32) * 16 + y];
      for (int x = 0; x < 8; x++)
        if (bits & (0x80U >> x)) line[x0 + 8 * i + x] = fg;
    }
    memcpy((void *)(fb + (y0 + y) * W), line, W);
  }
}

// empty progress bar as on the Greyhound boot menu: C_BAR_FRAME frame, C_BG inside (menu_progress.h fills it)
static void bar_empty(int row) {
  if (!vga_on) return;
  int y0 = 4 + 16 * row + 4;
  memset(line, C_BG, W);
  memset(line + MENU_BAR_X0, C_BAR_FRAME, MENU_BAR_W);
  for (int y = y0; y < y0 + MENU_BAR_H; y++) {
    if (y == y0 + 1)
      memset(line + MENU_BAR_X0 + 1, C_BG, MENU_BAR_W - 2);
    else if (y == y0 + MENU_BAR_H - 1)
      memset(line + MENU_BAR_X0, C_BAR_FRAME, MENU_BAR_W);
    memcpy((void *)(fb + y * W), line, W);
  }
}

static void vga_init(void) {
  MGR_SLOT0_CTRL = SLOT_CTRL_PMOD_EN;   // couple the slot before touching the fabric
  if (VGA_ID != VGA_ID_VALUE) { MGR_SLOT0_CTRL = SLOT_CTRL_DECOUPLE; return; }
  volatile uint8_t *pal = (volatile uint8_t *)MENU_PAL;
  for (int i = 0; i < 256; i++) pal[i] = (uint8_t)(i & 0x3F);
  menu_ring(0, MENU_RING_OUTER + MENU_RING_INNER, 0);   // logo dot ring (tools/logo_ring.py): white
  vga_on = 1;
  fill_rows(0, H, C_BG);
  VGA_FRAME_BASE = MENU_FB;
  VGA_PAL_BASE = MENU_PAL;
  VGA_CTRL = 1U;
}

// DI-OWAS banner (flash LOGO_ADDR), centred at the top; 0 if there is none
static int draw_logo(void) {
  uint32_t hdr[2];
  flash_read(LOGO_ADDR, (uint8_t *)hdr, sizeof hdr);
  uint32_t w = hdr[1] & 0xFFFFU, h = hdr[1] >> 16;
  if (!vga_on || hdr[0] != LOGO_MAGIC || w == 0 || w > W || h == 0 || h > 4 + 16 * ROW_GAMES) return 0;
  for (uint32_t y = 0; y < h; y++) {
    memset(line, C_BG, W);
    flash_read(LOGO_ADDR + 8U + y * w, line + (W - w) / 2, w);
    memcpy((void *)(fb + y * W), line, W);
  }
  return 1;
}

// ------------------------------------------------------------------ menu_core backend
static int screen_drawn;   // banner and hints once per boot: a CRC error line stays up when the menu runs again

void menu_be_screen(void) {
  if (screen_drawn) return;
  screen_drawn = 1;
  if (!draw_logo()) text_row(2, "DI-OWAS GAMES", C_TITLE, C_BG, 1);
  text_row(ROW_STATUS - 1, "UP/DOWN, A OR ENTER: START", C_HINT, C_BG, 1);
  text_row(ROW_HINT2, "IN GAME: SELECT+START OR F12 = MENU", C_HINT, C_BG, 1);
}

int menu_be_rows(void) { return MAX_SHOWN; }

void menu_be_row(int r, const char *text, int sel) {
  char s[MENU_LINE_MAX + 2] = "  ";   // list text from x = 32
  if (text) strcpy(s + 2, text);
  text_row(ROW_GAMES + r, s, sel ? C_SEL : C_TEXT, sel ? C_SEL_BG : C_BG, 0);
}

void menu_be_listed(const char *const *names, int n, int sel) {
  neorv32_uart0_printf("\n");
  for (int i = 0; i < n; i++)
    neorv32_uart0_printf(" %c %u  %s (%u KB)\n", i == sel ? '>' : ' ', i + 1, names[i], dir.game[i].size >> 10);
}

void menu_be_status(const char *text) { text_row(ROW_STATUS, text, C_STATUS, C_BG, 1); }

// ------------------------------------------------------------------ input
// keys: w/s, k/j or arrows move, Enter / space start, 1-8 pick and start; pad packets (pad_proto.h): up/down, A/Start
static pad_dec_t pad_dec;
static uint16_t pad_prev;
static int esc_st;            // 0, 1 after ESC, 2 after ESC [
static uint64_t menu_t0;

void menu_be_input_start(void) {
  pad_prev = ALL_HELD;
  menu_t0 = neorv32_cpu_get_cycle();
}

static int pad_event(uint8_t c) {
  uint16_t m;
  if (pad_decode(&pad_dec, c, &m) != PAD_DEC_OK) return MENU_EV_NONE;
  uint16_t down = (uint16_t)(m & ~pad_prev);
  pad_prev = m;
  if (down & (PAD_A | PAD_START)) return MENU_EV_PICK;
  if (down & PAD_DOWN) return MENU_EV_DOWN;
  if (down & PAD_UP) return MENU_EV_UP;
  return down ? MENU_EV_OTHER : MENU_EV_NONE;
}

int menu_be_event(void) {
  if (!neorv32_uart0_char_received()) return MENU_EV_NONE;
  uint8_t c = (uint8_t)neorv32_uart0_char_received_get();
  if (pad_dec.st != PAD_DEC_SYNC || c == PAD_SYNC) return pad_event(c);
  if (esc_st == 1) { esc_st = (c == '[') ? 2 : (c == KEY_ESC) ? 1 : 0; return MENU_EV_NONE; }   // Esc Esc [ ...
  if (esc_st == 2) {
    if (c >= '0' && c <= '9') return MENU_EV_NONE;   // ESC [ n ~ (F keys): ignore up to the '~'
    esc_st = 0;
    return c == 'A' ? MENU_EV_UP : c == 'B' ? MENU_EV_DOWN : MENU_EV_NONE;
  }
  if (c == KEY_ESC) { esc_st = 1; return MENU_EV_NONE; }
  if (c == 'w' || c == 'k') return MENU_EV_UP;
  if (c == 's' || c == 'j') return MENU_EV_DOWN;
  if (c == '\r' || c == '\n' || c == ' ') return MENU_EV_PICK;
  if (c >= '1' && c < '1' + GAMEDIR_MAX) return MENU_EV_ENTRY + (c - '1');
  return MENU_EV_NONE;
}

unsigned menu_be_seconds(void) { return (unsigned)((neorv32_cpu_get_cycle() - menu_t0) / F_CPU); }

// ------------------------------------------------------------------ loading
static int load(const game_t *g) {
  char s[MENU_LINE_MAX];
  neorv32_uart0_printf("loading %s: %u bytes from flash 0x%x to 0x%x\n", g->name, g->size, g->flash, g->load);
  menu_core_line(s, "LOADING ", g->name);
  text_row(ROW_STATUS, s, C_STATUS, C_BG, 1);
  bar_empty(ROW_BAR);
  menu_load_t copy;
  menu_load_init(&copy, vga_on ? menu_fill_outer : menu_fill_none, 0, 0, 0);
  uint64_t t0 = neorv32_cpu_get_cycle();
  uint32_t crc = 0xFFFFFFFFU, done = 0;
  uint8_t *dst = (uint8_t *)g->load;
  while (done < g->size) {
    uint32_t n = g->size - done < CHUNK ? g->size - done : CHUNK;
    flash_read(g->flash + done, buf, n);
    crc = crc32_update(crc, buf, n);
    memcpy(dst + done, buf, n);
    done += n;
    if ((done & PROGRESS_EVERY) == 0 || done == g->size) {
      neorv32_uart0_printf("  %u KB\r", done >> 10);
      menu_load_to(&copy, (unsigned)((uint64_t)MENU_PCT_FULL * done / g->size));
    }
  }
  crc = ~crc;
  uint32_t ms = (uint32_t)((neorv32_cpu_get_cycle() - t0) / (F_CPU / 1000U));
  neorv32_uart0_printf("\nloaded in %u ms, crc %x (%s)\n", ms, crc, crc == g->crc ? "OK" : "MISMATCH");
  if (crc != g->crc) { text_row(ROW_HINT2, "CRC ERROR - FLASH IMAGE BROKEN", C_ERR, C_BG, 1); return -1; }
  // second phase: the game fills this bar during its start-up (gamemenu/menu_progress.h, same geometry)
  menu_core_line(s, "STARTING ", g->name);
  text_row(ROW_STATUS, s, C_STATUS, C_BG, 1);
  bar_empty(ROW_BAR);
  return 0;
}

int main(void) {
  neorv32_rte_setup();
  neorv32_uart0_setup(BAUD, 0);
  int returning = install_resident();
  vga_init();
  neorv32_uart0_printf("\nDI-OWAS game menu%s\n", returning ? " (back from a game)" : "");
  if (!neorv32_spi_available()) { neorv32_uart0_printf("no SPI host\n"); text_row(ROW_GAMES, "NO SPI HOST", C_ERR, C_BG, 1); for (;;); }
  flash_init(CLK_PRSC_4, 0);   // 50 MHz / 8 = 6.25 MHz SPI clock
  uint32_t id = flash_jedec_id();
  neorv32_uart0_printf("flash JEDEC %x (%u KB)\n", id, (id & 0xFFU) >= 10U && (id & 0xFFU) <= 30U ? (1U << (id & 0xFFU)) >> 10 : 0);
  flash_read(GAMEDIR_ADDR, (uint8_t *)&dir, sizeof dir);
  if (dir.magic != GAMEDIR_MAGIC || dir.count == 0 || dir.count > GAMEDIR_MAX) {
    neorv32_uart0_printf("no game directory at 0x%x (magic %x)\n", GAMEDIR_ADDR, dir.magic);
    text_row(ROW_GAMES, "NO GAMES IN THE FLASH", C_ERR, C_BG, 1);
    for (;;);
  }
  static const char *names[GAMEDIR_MAX];
  for (uint32_t i = 0; i < dir.count; i++) names[i] = dir.game[i].name;
  for (;;) {
    unsigned wait_s = returning ? 0 : AUTO_SEC;
    neorv32_uart0_printf("1-%u or w/s + Enter (pad: up/down + A)", dir.count);
    if (wait_s) neorv32_uart0_printf("; %s starts in %u s", dir.game[0].name, wait_s);
    neorv32_uart0_printf("\n");
    int sel = menu_core_run(names, (int)dir.count, 0, wait_s);
    text_row(ROW_STATUS, "", C_BG, C_BG, 1);
    const game_t *g = &dir.game[sel];
    if (load(g) == 0) {
      neorv32_uart0_printf("starting %s\n", g->name);
      while (neorv32_uart0_tx_busy()) ;
      ((void (*)(void))g->load)();
    }
    returning = 1;
  }
  return 0;
}
