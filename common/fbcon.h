// fbcon.h — text console on the framebuffer (5x7 font, 26x15 cells), mirrored to UART.
// The UART TX pad is dead on the die we tested, but the mirror is what sims and host builds read.
#ifndef COMMON_FBCON_H
#define COMMON_FBCON_H

#include <stdint.h>

#include "fb.h"

#define FBCON_CELL_W 6
#define FBCON_CELL_H 8
#define FBCON_COLS   (FB_WIDTH / FBCON_CELL_W)
#define FBCON_ROWS   (FB_HEIGHT / FBCON_CELL_H)

void fbcon_init(void);
void fbcon_colour(uint8_t fg, uint8_t bg);
void fbcon_goto(int col, int row);
int fbcon_row(void);
void fbcon_putc(char c);
void fbcon_puts(const char *s);
void fbcon_printf(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
#if FBCON_SINK
// While a sink is set, text goes to UART and to sink(c) only, not onto the screen (menu loading screen); NULL = draw.
void fbcon_set_sink(void (*sink)(char c));
#endif

#endif
