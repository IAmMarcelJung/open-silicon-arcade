/* lcd.c — ILI9341 on the gf180 LCD SPI: byte writes (held by the SoC while busy), D/C = gpo bit 0. The console
 * goes to the debug SPI (gpo dbg_sel: LCD deselected, the RP2040 captures the bytes). */

#include <stddef.h>
#include <stdint.h>

#include "lcd.h"
#include "gf180.h"
#include "ili9341.h"
#include "libc_rofs.h"

#define DELAY_LOOP_CLK 2U    /* lower bound of addi + bnez: the delays only get longer */
#define BYTE_BITS      8U
#define PX_BYTES       2U    /* RGB565 */

static uint8_t gpo_dc;       /* D/C as last set (the console restores it) */

static void set_dc(unsigned dc)
{
    gpo_dc = dc ? GF_GPO_DC : 0U;
    GF_GPO = gpo_dc;
}

static void delay_ms(unsigned ms)
{
    uint32_t n = ms * (F_CPU / MS_PER_S / DELAY_LOOP_CLK);
    __asm__ volatile("1: addi %0, %0, -1\n bnez %0, 1b" : "+r"(n));
}

static void cmd(uint8_t c, const uint8_t *args, unsigned n)
{
    set_dc(0U);
    GF_SPI = c;
    if (!n)
        return;
    set_dc(1U);
    while (n--)
        GF_SPI = *args++;
}

static void range(uint8_t c, unsigned a, unsigned b)
{
    const uint8_t args[] = {(uint8_t)(a >> BYTE_BITS), (uint8_t)a, (uint8_t)(b >> BYTE_BITS), (uint8_t)b};
    cmd(c, args, sizeof args);
}

void lcd_pixels_begin(unsigned x0, unsigned y0, unsigned w, unsigned h)
{
    range(CMD_CASET, x0, x0 + w - 1U);
    range(CMD_PASET, y0, y0 + h - 1U);
    cmd(CMD_RAMWR, 0, 0);
    set_dc(1U);
}

void lcd_init(void)
{
    static const uint8_t madctl = MADCTL_LANDSCAPE_BGR, colmod = COLMOD_RGB565;
    cmd(CMD_SWRESET, 0, 0);
    delay_ms(SWRESET_MS);
    cmd(CMD_SLPOUT, 0, 0);
    delay_ms(SLPOUT_MS);
    cmd(CMD_MADCTL, &madctl, 1U);
    cmd(CMD_COLMOD, &colmod, 1U);
    cmd(CMD_DISPON, 0, 0);
    lcd_pixels_begin(0U, 0U, LCD_W, LCD_H);   /* clear to black */
    for (unsigned i = 0; i < LCD_W * LCD_H * PX_BYTES; i++)
        GF_SPI = 0U;
}

void rofs_console_write(const char *p, size_t n)
{
    GF_GPO = GF_GPO_DBG;
    for (size_t i = 0; i < n; i++)
        GF_SPI = (uint8_t)p[i];
    GF_GPO = gpo_dc;
}
