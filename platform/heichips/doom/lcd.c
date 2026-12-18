/* lcd.c — ILI9341 over the FazyRV ExoTiny SPI master (wb_spi.sv: MSB first from bit 31). */

#include "lcd.h"
#include "exotiny.h"
#include "ili9341.h"
#define DELAY_LOOP_CLK 70U   /* addi 31 + bnez 39 (ExoTiny RTL) */
#define BYTE_SHIFT  24U      /* 1-byte transfers send bits [31:24] */
#define WORD_BYTES  4U
#define PX_PER_WORD 2U

void lcd_wait(void)
{
    while (!(REG_SPISTAT & SPISTAT_RDY))
        ;
}

static void delay_ms(unsigned ms)
{
    uint32_t n = ms * (F_CPU / MS_PER_S / DELAY_LOOP_CLK);
    __asm__ volatile("1: addi %0, %0, -1\n bnez %0, 1b" : "+r"(n));
}

static void spi_mode(unsigned bytes, unsigned dc)
{
    lcd_wait();
    REG_SPICTRL = ((bytes - 1U) << SPICTRL_SIZE_SHIFT) | SPICTRL_PRESC_FAST;
    REG_GPO = GPO_SOFTCS | (dc ? GPO_PIN : 0U);
}

static void put_byte(uint8_t b)
{
    lcd_wait();
    REG_SPIDATA = (uint32_t)b << BYTE_SHIFT;
}

static void cmd(uint8_t c, const uint8_t *args, unsigned n)
{
    spi_mode(1U, 0U);
    put_byte(c);
    if (!n)
        return;
    spi_mode(1U, 1U);
    while (n--)
        put_byte(*args++);
}

static void range(uint8_t c, unsigned a, unsigned b)
{
    const uint8_t args[] = {(uint8_t)(a >> 8), (uint8_t)a, (uint8_t)(b >> 8), (uint8_t)b};
    cmd(c, args, sizeof args);
}

void lcd_pixels_begin(unsigned x0, unsigned y0, unsigned w, unsigned h)
{
    range(CMD_CASET, x0, x0 + w - 1U);
    range(CMD_PASET, y0, y0 + h - 1U);
    cmd(CMD_RAMWR, 0, 0);
    spi_mode(WORD_BYTES, 1U);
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
    for (unsigned i = 0; i < LCD_W * LCD_H / PX_PER_WORD; i++) {
        lcd_wait();
        REG_SPIDATA = 0U;
    }
}
