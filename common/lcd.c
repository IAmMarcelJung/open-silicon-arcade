// lcd.c — ILI9341 on the lcd_fb / lcd_lean / lcd_fifo fabric designs (see lcd.h).
#include "lcd.h"

#include <soc.h>

#include "cpu.h"

#define LCD_REG(off) (*(volatile uint32_t *)(LCD_BASE + (off)))

// Panel waits (datasheet 15.4, 8.2.12): RESX low >= 10 us, commands >= 5 ms after RESX / SWRESET /
// SLPOUT, SLPOUT >= 120 ms after reset. Margins added.
#define LCD_T_RESET_US  20u
#define LCD_T_CMD_MS    6u
#define LCD_T_SLPOUT_MS 125u
#define US_PER_MS       1000u
#define CYCLES_PER_US   (F_CPU / 1000000u)
#define DIV_FROM_SCK_DIVISOR 2u   // SCK = f / (2 * (DIV + 1))
#define CONFIG_WAIT_MAX 1000000u
#define BYTE_BITS       8u

static uint32_t ctrl_shadow;
static unsigned write_div;

static void wait_us(uint32_t us)
{
    cpu_spin_cycles(us * CYCLES_PER_US);
}

static void wait_ms(uint32_t ms)
{
    for (uint32_t i = 0; i < ms; i++)
        wait_us(US_PER_MS);
}

#ifdef FB_LCD_FIFO
#define CTRL_ONE_SHOT (LCD_CTRL_START | LCD_CTRL_CLR_OVF)
#else
#define CTRL_ONE_SHOT LCD_CTRL_START
#endif

static void ctrl_write(uint32_t v)
{
    ctrl_shadow = v & ~CTRL_ONE_SHOT;
    LCD_REG(LCD_REG_CTRL) = v;
}

unsigned lcd_div_for(uint32_t f_hz, uint32_t sck_hz, unsigned min_div)
{
    uint32_t per = DIV_FROM_SCK_DIVISOR * sck_hz;
    unsigned div = (unsigned)((f_hz + per - 1u) / per);   // DIV + 1
    div = div ? div - 1u : 0u;
    if (div < min_div)
        div = min_div;
    return div > LCD_CTRL_DIV_MASK ? LCD_CTRL_DIV_MASK : div;
}

void lcd_set_div(unsigned div)
{
    ctrl_write((ctrl_shadow & ~(LCD_CTRL_DIV_MASK << LCD_CTRL_DIV_SHIFT)) |
               ((div & LCD_CTRL_DIV_MASK) << LCD_CTRL_DIV_SHIFT));
}

uint32_t lcd_status(void)
{
    return LCD_REG(LCD_REG_STATUS);
}

void lcd_wait_idle(void)
{
    while (lcd_status() & LCD_ST_BUSY)
        ;
}

// lcd_lean drops CMD writes while a byte is queued (lcd_fb would stall): poll first.
static void cmd_write(uint32_t v)
{
    while (lcd_status() & LCD_ST_CMDQ)
        ;
    LCD_REG(LCD_REG_CMD) = v;
}

void lcd_cmd(uint8_t c)
{
    cmd_write(c);
}

void lcd_data(uint8_t d)
{
    cmd_write(LCD_CMD_DC | d);
}

static void data16(uint16_t v)
{
    lcd_data((uint8_t)(v >> BYTE_BITS));
    lcd_data((uint8_t)v);
}

uint32_t lcd_read(uint8_t c, unsigned nbytes)
{
    unsigned div = (ctrl_shadow >> LCD_CTRL_DIV_SHIFT) & LCD_CTRL_DIV_MASK;
    uint32_t v = 0;
    lcd_wait_idle();
    lcd_set_div(lcd_div_for(F_CPU, LCD_SCK_READ_SPEC_HZ, 1u));
    cmd_write(LCD_CMD_HOLD | c);
    for (unsigned i = 0; i < nbytes; i++) {
        cmd_write(LCD_CMD_READ | (i + 1u < nbytes ? LCD_CMD_HOLD : 0u));
        lcd_wait_idle();
        v = (v << 8) | ((lcd_status() >> LCD_ST_RX_SHIFT) & LCD_BYTE_MASK);
    }
    lcd_set_div(div);
    return v;
}

bool lcd_init(void)
{
    for (uint32_t t = 0; *REG_FABRIC_CONFIG_BUSY; t++)
        if (t == CONFIG_WAIT_MAX)
            return false;
    cpu_cycle_counter_enable();
    write_div = lcd_div_for(F_CPU, LCD_SCK_HZ, 0u);
    ctrl_write(write_div << LCD_CTRL_DIV_SHIFT);   // RESX low, backlight off
    wait_us(LCD_T_RESET_US);
    ctrl_write(ctrl_shadow | LCD_CTRL_RST);
    wait_ms(LCD_T_SLPOUT_MS);
    lcd_cmd(LCD_C_SWRESET);
    lcd_wait_idle();
    wait_ms(LCD_T_SLPOUT_MS);
    lcd_cmd(LCD_C_SLPOUT);
    lcd_wait_idle();
    wait_ms(LCD_T_CMD_MS);
    lcd_cmd(LCD_C_COLMOD);
    lcd_data(LCD_COLMOD_16BPP);
    lcd_cmd(LCD_C_MADCTL);
    lcd_data(LCD_MADCTL);
    lcd_cmd(LCD_C_CASET);   // lcd_lean frames are RAMWR only
    data16(0);
    data16(LCD_WIDTH - 1u);
    lcd_cmd(LCD_C_PASET);
    data16(0);
    data16(LCD_HEIGHT - 1u);
    lcd_cmd(LCD_C_DISPON);
    lcd_wait_idle();
    ctrl_write(ctrl_shadow | LCD_CTRL_LED);
#ifdef LCD_NO_MISO
    return true;
#else
    return lcd_read(LCD_C_RDDPM, 1u) == LCD_RDDPM_ON;
#endif
}

void lcd_auto(bool on)
{
    ctrl_write(on ? ctrl_shadow | LCD_CTRL_AUTO : ctrl_shadow & ~LCD_CTRL_AUTO);
}

void lcd_frame_start(void)
{
    LCD_REG(LCD_REG_CTRL) = ctrl_shadow | LCD_CTRL_START;
}

bool lcd_frame_busy(void)
{
    return lcd_status() & (LCD_ST_FRAME | LCD_ST_START);
}

void lcd_frame_wait(void)
{
    while (lcd_frame_busy())
        ;
}

uint8_t lcd_frames(void)
{
    return (uint8_t)(lcd_status() >> LCD_ST_FRAMES_SHIFT);
}

#ifdef FB_LCD_FIFO
// fb.h byte -> RGB565 (as lcd_spi.sv): shade = 2*level - (lsb clear), channel = round(shade * max / 6)
#define PAL_WORDS       (LCD_PAL_N / 2u)
#define HALF_BITS       16u
#define R5_MAX          31u
#define G6_MAX          63u
#define B5_MAX          31u
#define R5_SHIFT        11u
#define G6_SHIFT        5u
#define SHADE_MAX       6u
#define LEVEL_MAX       3u
#define R8_TO_5         3u
#define G8_TO_6         2u
#define B8_TO_5         3u
#define RGB_BYTES       3u
#define FB_R_LSB_BIT    7u
#define FB_G_LSB_BIT    6u
#define FB_R_SHIFT      4u
#define FB_G_SHIFT      2u
#define FB_LEVEL_MASK   3u

static uint32_t round_div(uint32_t num, uint32_t den)
{
    return (2u * num + den) / (2u * den);
}

static uint32_t shade(uint32_t level, uint32_t lsb)
{
    return level ? 2u * level - 1u + lsb : 0u;
}

static void pal_write(const uint16_t *e)
{
    for (uint32_t k = 0; k < PAL_WORDS; k++)
        LCD_REG(LCD_REG_PAL + k * sizeof(uint32_t)) = ((uint32_t)e[2u * k + 1u] << HALF_BITS) | e[2u * k];
}

void lcd_palette565(const uint16_t rgb565[LCD_PAL_N])
{
    pal_write(rgb565);
}

void lcd_palette_rgb(const uint8_t rgb[3 * LCD_PAL_N])
{
    uint16_t e[LCD_PAL_N];
    for (uint32_t i = 0; i < LCD_PAL_N; i++) {
        const uint8_t *c = &rgb[RGB_BYTES * i];
        e[i] = (uint16_t)(((uint32_t)(c[0] >> R8_TO_5) << R5_SHIFT) | ((uint32_t)(c[1] >> G8_TO_6) << G6_SHIFT) |
                          (c[2] >> B8_TO_5));
    }
    pal_write(e);
}

void lcd_palette_fb(void)
{
    uint16_t e[LCD_PAL_N];
    for (uint32_t p = 0; p < LCD_PAL_N; p++) {
        uint32_t sr = shade((p >> FB_R_SHIFT) & FB_LEVEL_MASK, (p >> FB_R_LSB_BIT) & 1u);
        uint32_t sg = shade((p >> FB_G_SHIFT) & FB_LEVEL_MASK, (p >> FB_G_LSB_BIT) & 1u);
        uint32_t b = p & FB_LEVEL_MASK;
        e[p] = (uint16_t)((round_div(sr * R5_MAX, SHADE_MAX) << R5_SHIFT) |
                          (round_div(sg * G6_MAX, SHADE_MAX) << G6_SHIFT) | round_div(b * B5_MAX, LEVEL_MAX));
    }
    pal_write(e);
}

void lcd_frame_begin(void)
{
    while (lcd_status() & LCD_ST_START)
        ;
    LCD_REG(LCD_REG_CTRL) = ctrl_shadow | LCD_CTRL_START;
}

uint32_t lcd_free(void)
{
    uint32_t s = lcd_status();
    uint32_t slots = (s >> LCD_ST_SLOTS_SHIFT) & LCD_ST_FIELD_MASK;
    uint32_t rows = (s >> LCD_ST_ROWS_SHIFT) & LCD_ST_FIELD_MASK;
    uint32_t words = (s >> LCD_ST_WORDS_SHIFT) & LCD_ST_FIELD_MASK;
    return (slots - rows) * LCD_ROW_WORDS - words;
}

uint32_t lcd_free_rows(void)
{
    uint32_t s = lcd_status();
    uint32_t slots = (s >> LCD_ST_SLOTS_SHIFT) & LCD_ST_FIELD_MASK;
    uint32_t rows = (s >> LCD_ST_ROWS_SHIFT) & LCD_ST_FIELD_MASK;
    uint32_t partial = ((s >> LCD_ST_WORDS_SHIFT) & LCD_ST_FIELD_MASK) ? 1u : 0u;
    return slots - rows - partial;
}

uint32_t lcd_push(const uint32_t *w, uint32_t n)
{
    uint32_t f = lcd_free();
    if (n > f)
        n = f;
    for (uint32_t i = 0; i < n; i++)
        LCD_REG(LCD_REG_FIFO) = w[i];
    return n;
}

void lcd_push_frame(const uint8_t *px)
{
    const uint32_t *w = (const uint32_t *)px;   // 4-byte aligned
    const uint32_t total = LCD_ROW_WORDS * LCD_FRAME_ROWS;
    lcd_frame_begin();
    for (uint32_t done = 0; done < total; )
        done += lcd_push(w + done, total - done);
}

#define IRQ_FREE_DEFAULT 8u
static uint32_t irq_free = IRQ_FREE_DEFAULT;

uint32_t lcd_irq_word(uint32_t free_rows)
{
    uint32_t slots = (lcd_status() >> LCD_ST_SLOTS_SHIFT) & LCD_ST_FIELD_MASK;
    uint32_t qmax = free_rows < slots ? slots - free_rows : 0u;
    return LCD_IRQ_EN | (qmax << LCD_IRQ_QMAX_SHIFT);
}

void lcd_irq_threshold(uint32_t free_rows)
{
    irq_free = free_rows;
}

void lcd_irq_enable(bool on)
{
    lcd_isr_irq(on ? lcd_irq_word(irq_free) : 0u);
}

bool lcd_fifo_overflow(bool clear)
{
    bool f = lcd_status() & LCD_ST_OVF;
    if (f && clear)
        LCD_REG(LCD_REG_CTRL) = ctrl_shadow | LCD_CTRL_CLR_OVF;
    return f;
}
#endif
