#ifndef LCD_H
#define LCD_H
/* ILI9341 320x240 SPI LCD on the ExoTiny SPI master; D/C = the GPO pad, CS tied low. */

#include <stdint.h>

#define LCD_W 320U
#define LCD_H 240U

void lcd_init(void);
/* Window [x0, x0+w) x [y0, y0+h), RAMWR, then 32-bit data mode: each REG_SPIDATA write = 2 RGB565
 * pixels (high half first). Callers must space writes >= LCD_WORD_CLK clocks (wb_spi drops writes
 * while busy) or call lcd_wait(). */
void lcd_pixels_begin(unsigned x0, unsigned y0, unsigned w, unsigned h);
void lcd_wait(void);
/* sck = clk/2: 32 bits = 64 half-bit ticks + 1 */
#define LCD_WORD_CLK 65U

#endif
