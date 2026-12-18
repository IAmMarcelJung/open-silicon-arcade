// lcd.h — ILI9341 SPI LCD (KMRTM28028-SPI) behind the lcd_fb / lcd_lean / lcd_fifo fabric designs
// (bringup designs/greyhound/): 160x120 pixels sent as 320x240 RGB565, each pixel 2x2.
// Call after the bitstream is loaded and REG_XIF_OR_PERIPH = 1 (fb_load). lcd_lean: write-only
// (no MISO, CMD HOLD/READ, frame counter), DIV 0..3, frames RAMWR-only (window set in lcd_init).
// lcd_fifo (FB_LCD_FIFO): no framebuffer; the CPU pushes rows of 8-bit palette indices (4 px/word,
// x ascending from bit 0) into a row FIFO, each frame = 120 rows after lcd_frame_begin; RGB565
// palette in the fabric; fabric_irq[0] (lcd_irq_*) while enough rows are free. Otherwise as lcd_lean.
// LCD_BASE: register block (lcd_fifo: FABRIC_BASE + 0x400000, also right for the standalone design).
#ifndef COMMON_LCD_H
#define COMMON_LCD_H

#include <stdbool.h>
#include <stdint.h>

// Registers (LCD_BASE + offset), 32-bit access
#ifdef FB_LCD_FIFO
#define LCD_REG_CTRL        0x008u    // W
#define LCD_REG_CMD         0x00Cu    // W
#define LCD_REG_STATUS      0x008u    // R
#define LCD_REG_FIFO        0x010u    // W: push one word of 4 palette indices
#define LCD_REG_IRQ         0x014u    // W: [0] enable [13:8] QMAX: irq while queued rows <= QMAX
#define LCD_REG_PAL         0x200u    // W: 128 words, entries 2k [15:0] / 2k+1 [31:16]
#else
#define LCD_REG_CTRL        0x8000u   // W
#define LCD_REG_CMD         0x8004u   // W
#define LCD_REG_STATUS      0x8000u   // R
#endif
#define LCD_CTRL_RST        (1u << 0)   // RESET pin level
#define LCD_CTRL_LED        (1u << 1)   // backlight pin
#define LCD_CTRL_AUTO       (1u << 2)   // frames back to back
#define LCD_CTRL_START      (1u << 3)   // queue one frame
#define LCD_CTRL_DIV_SHIFT  4           // SPI bit = DIV+1 core cycles = 2*(DIV+1) clocks
#define LCD_CTRL_DIV_MASK   0xFu
#define LCD_CTRL_CLR_OVF    (1u << 6)   // lcd_fifo: clear the overflow flag
#define LCD_IRQ_EN          (1u << 0)   // lcd_fifo LCD_REG_IRQ
#define LCD_IRQ_QMAX_SHIFT  8
#define LCD_CMD_DC          (1u << 8)
#define LCD_CMD_HOLD        (1u << 9)   // CS stays low after the byte
#define LCD_CMD_READ        (1u << 10)  // shift MISO into RX (needs DIV > 0)
#define LCD_ST_BUSY         (1u << 0)   // byte in flight or queued (CS may stay low after HOLD)
#define LCD_ST_FRAME        (1u << 1)
#define LCD_ST_START        (1u << 2)
#define LCD_ST_CMDQ         (1u << 3)
#define LCD_ST_RX_SHIFT     8
#define LCD_ST_FRAMES_SHIFT 16
#define LCD_BYTE_MASK       0xFFu
// lcd_fifo status
#define LCD_ST_OVF          (1u << 4)   // a push found no free slot (dropped), sticky
#define LCD_ST_WAIT         (1u << 5)   // frame waits for a row (SPI paused)
#define LCD_ST_IRQ          (1u << 6)   // fabric_irq[0] level
#define LCD_ST_ROWS_SHIFT   8           // complete rows queued (incl. the one shown)
#define LCD_ST_WORDS_SHIFT  16          // words pushed into the row being filled
#define LCD_ST_SLOTS_SHIFT  24          // FIFO depth in rows
#define LCD_ST_FIELD_MASK   0x3Fu
#define LCD_ROW_WORDS       40u         // 160 px / 4
#define LCD_FRAME_ROWS      120u
#define LCD_PAL_N           256u

// ILI9341 (datasheet V1.11)
#define LCD_C_SWRESET   0x01u
#define LCD_C_RDDID     0x04u   // dummy clock + 24 bits
#define LCD_C_RDDPM     0x0Au
#define LCD_C_RDDMADCTL 0x0Bu
#define LCD_C_RDDCOLMOD 0x0Cu
#define LCD_C_SLPOUT    0x11u
#define LCD_C_CASET     0x2Au
#define LCD_C_PASET     0x2Bu
#define LCD_C_DISPON    0x29u
#define LCD_C_MADCTL    0x36u
#define LCD_C_COLMOD    0x3Au
#define LCD_MADCTL_MY   0x80u
#define LCD_MADCTL_MX   0x40u
#define LCD_MADCTL_MV   0x20u
#define LCD_MADCTL_BGR  0x08u
#define LCD_COLMOD_16BPP 0x55u
#define LCD_RDDPM_RESET 0x08u   // normal mode on, sleep in, display off
#define LCD_RDDPM_ON    0x9Cu   // + booster, sleep out, display on

#define LCD_WIDTH       320u
#define LCD_HEIGHT      240u
#if defined(FB_LCD_LEAN) || defined(FB_LCD_FIFO)
#define LCD_NO_MISO
#endif
#ifndef LCD_BASE
#ifdef FB_LCD_FIFO
#define LCD_BASE (FABRIC_BASE + 0x400000u)
#else
#define LCD_BASE FABRIC_BASE
#endif
#endif

// Landscape; mounting may need MY|MX|MV|BGR (bench pick: lcd_test orientation markers).
#ifndef LCD_MADCTL
#define LCD_MADCTL (LCD_MADCTL_MV | LCD_MADCTL_BGR)
#endif
// SCK limits (datasheet 18.3.4): write cycle >= 100 ns, read cycle >= 150 ns. LCD_SCK_HZ overrides
// the write clock (the panel usually runs well beyond 10 MHz).
#define LCD_SCK_WRITE_SPEC_HZ 10000000u
#define LCD_SCK_READ_SPEC_HZ  6666666u
#ifndef LCD_SCK_HZ
#define LCD_SCK_HZ LCD_SCK_WRITE_SPEC_HZ
#endif

// Smallest DIV with SCK <= sck_hz at clock f_hz (min_div: 1 for reads).
unsigned lcd_div_for(uint32_t f_hz, uint32_t sck_hz, unsigned min_div);
void lcd_set_div(unsigned div);
uint32_t lcd_status(void);
void lcd_wait_idle(void);
void lcd_cmd(uint8_t c);
void lcd_data(uint8_t d);
// Command + nbytes read bytes (CS held), MSB first; switches to the read DIV meanwhile.
uint32_t lcd_read(uint8_t c, unsigned nbytes);
// RESX pulse, SWRESET, SLPOUT, COLMOD 16 bpp, MADCTL, CASET/PASET, DISPON, backlight; write DIV from
// LCD_SCK_HZ. true = RDDPM reads LCD_RDDPM_ON (false also when MISO is not wired; LCD_NO_MISO: true).
bool lcd_init(void);
void lcd_auto(bool on);
void lcd_frame_start(void);
bool lcd_frame_busy(void);   // frame sent or queued
void lcd_frame_wait(void);
uint8_t lcd_frames(void);    // frames sent, mod 256

#ifdef FB_LCD_FIFO
#include <soc.h>
// ISR-safe (inline, no lcd.c calls): push, free words, arm/disarm the irq (lcd_irq_word once outside).
#define LCD_FIFO_REG(off) (*(volatile uint32_t *)(LCD_BASE + (off)))
static inline void lcd_isr_push(uint32_t w)
{
    LCD_FIFO_REG(LCD_REG_FIFO) = w;
}
static inline uint32_t lcd_isr_free(void)
{
    uint32_t s = LCD_FIFO_REG(LCD_REG_STATUS);
    return (((s >> LCD_ST_SLOTS_SHIFT) & LCD_ST_FIELD_MASK) - ((s >> LCD_ST_ROWS_SHIFT) & LCD_ST_FIELD_MASK)) *
           LCD_ROW_WORDS - ((s >> LCD_ST_WORDS_SHIFT) & LCD_ST_FIELD_MASK);
}
static inline void lcd_isr_irq(uint32_t irq_word)   // lcd_irq_word(...) to arm, 0 to disarm
{
    LCD_FIFO_REG(LCD_REG_IRQ) = irq_word;
}
uint32_t lcd_irq_word(uint32_t free_rows);          // enabled, irq while free rows >= free_rows

void lcd_palette565(const uint16_t rgb565[LCD_PAL_N]);
void lcd_palette_rgb(const uint8_t rgb[3 * LCD_PAL_N]);   // 8-bit R, G, B per entry (Doom PLAYPAL order)
void lcd_palette_fb(void);       // index = fb.h byte format (same colours as lcd_fb / lcd_lean)
void lcd_frame_begin(void);      // queue one frame (waits while a START is still queued)
uint32_t lcd_free(void);         // words that fit now
uint32_t lcd_free_rows(void);    // whole rows that fit now
uint32_t lcd_push(const uint32_t *w, uint32_t n);   // pushes min(n, lcd_free()), returns that
void lcd_push_frame(const uint8_t *px);             // blocking: frame_begin + 160x120 indices
bool lcd_fifo_overflow(bool clear);
// fabric_irq[0] (CPU irq 16): level while enabled and free rows >= threshold; drops when rows are
// pushed or on disable (disable when there is nothing to push, it stays high otherwise).
void lcd_irq_threshold(uint32_t free_rows);         // takes effect with lcd_irq_enable(true)
void lcd_irq_enable(bool on);
#endif

#endif
