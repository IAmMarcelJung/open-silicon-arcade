#ifndef GF180_LCD_H
#define GF180_LCD_H
/* ILI9341 320x240 SPI LCD on the gf180 LCD SPI (byte writes, D/C on gpo). */

#define LCD_W 320U
#define LCD_H 240U

void lcd_init(void);
/* Window [x0, x0+w) x [y0, y0+h), RAMWR, then D/C = data: pixel bytes (GF_SPI) or palette indices (GF_PIX). */
void lcd_pixels_begin(unsigned x0, unsigned y0, unsigned w, unsigned h);

#endif
