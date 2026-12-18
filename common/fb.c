// fb.c — designer vga_framebuffer_periph framebuffer (see fb.h).
// FB_VGA_FB50: same map, bringup design vga_fb50 (50 MHz SoC clock, registered CPU_IF).
// FB_VGA_FB50H: same map, bringup design vga_fb50h (fabric logic at half rate, 50 MHz SoC clock).
// FB_VGA_MARK: same map, bringup design vga_fb_mark = vga_framebuffer_periph + FRAME_MARK strobe
// (FABRIC_BASE + 0x400004, toggles Pmod J13 pin 1; Doom FRAME_MARK=1).
// FB_LCD_FB / FB_LCD_LEAN: same map, bringup design lcd_fb / lcd_lean (ILI9341 SPI LCD, see lcd.h;
// lcd_lean has 5 SRAMs); fb_init also runs the panel init and starts continuous refresh.
// FB_ICACHE_FB: same map, bringup design icache_fb (f8: fb + instruction cache window at
// FABRIC_BASE + 0x800000; other variants: -DFB_ICACHE_TOP=icache_fb_p8 ...); fb_init waits until
// the cache is ready (code may run from it next).
// FB_LCD_FIFO: bringup design lcd_fifo has no framebuffer: fb_* draw into a RAM copy, shown with
// lcd_push_frame(fb_mem()); index = fb.h byte format via lcd_palette_fb (set by fb_init).
#include "fb.h"
#include "cpu.h"

// FB_CFG_RETRY=1: fb_init loads through fab_cfg_load (resync, hash check, retry; failure = wfi).
#ifndef FB_CFG_RETRY
#define FB_CFG_RETRY 0
#endif
#if FB_CFG_RETRY && !defined(HOST_BUILD)
#include "fab_cfg.h"
#endif

#ifdef HOST_BUILD
#include <stdio.h>
static uint8_t host_fb[FB_SIZE];
#define FB_PTR ((volatile uint8_t *)host_fb)
#else
#include <soc.h>
#if defined(FB_VGA_MARK)
#include <vga_fb_mark/vga_fb_mark.h>
#define FB_BITSTREAM vga_fb_mark_bitstream
#elif defined(FB_VGA_FB50H)
#include <vga_fb50h/vga_fb50h.h>
#define FB_BITSTREAM vga_fb50h_bitstream
#elif defined(FB_VGA_FB50)
#include <vga_fb50/vga_fb50.h>
#define FB_BITSTREAM vga_fb50_bitstream
#elif defined(FB_LCD_FB)
#include <lcd_fb/lcd_fb.h>
#include "lcd.h"
#define FB_BITSTREAM lcd_fb_bitstream
#elif defined(FB_LCD_LEAN)
#include <lcd_lean/lcd_lean.h>
#include "lcd.h"
#define FB_BITSTREAM lcd_lean_bitstream
#elif defined(FB_ICACHE_FB)
// FB_ICACHE_TOP = design variant (header icache_fb/<top>.h, array <top>_bitstream).
#ifndef FB_ICACHE_TOP
#define FB_ICACHE_TOP icache_fb_f8
#endif
#define FB_CAT_(a, b) a##b
#define FB_CAT(a, b)  FB_CAT_(a, b)
#define FB_STR_(x)    #x
#define FB_STR(x)     FB_STR_(x)
#include FB_STR(icache_fb/FB_ICACHE_TOP.h)
#define FB_BITSTREAM FB_CAT(FB_ICACHE_TOP, _bitstream)
#elif defined(FB_LCD_FIFO)
#include <lcd_fifo/lcd_fifo.h>
#include "lcd.h"
#define FB_BITSTREAM lcd_fifo_bitstream
#else
#include <vga_framebuffer_periph/vga_framebuffer_periph.h>
#define FB_BITSTREAM vga_framebuffer_periph_bitstream
#endif
#if defined(FB_LCD_FIFO) && defined(FB_FIFO_SHADOW_ADDR)
#define FB_PTR ((volatile uint8_t *)(FB_FIFO_SHADOW_ADDR))   // e.g. PSRAM_BASE (bsp: .bss in 8 KB SRAM)
#elif defined(FB_LCD_FIFO)
static uint8_t fifo_fb[FB_SIZE] __attribute__((aligned(sizeof(uint32_t))));
#define FB_PTR ((volatile uint8_t *)fifo_fb)
#else
#define FB_PTR ((volatile uint8_t *)FABRIC_BASE)
#endif
// REG_XIF_OR_PERIPH value: CPU bus -> fabric CPU_IF.
#define FABRIC_MODE_PERIPH 1
#endif

volatile uint8_t *fb_mem(void)
{
    return FB_PTR;
}

void fb_load(void)
{
#ifndef HOST_BUILD
    const unsigned n = sizeof(FB_BITSTREAM) / sizeof(FB_BITSTREAM[0]);
    for (unsigned i = 0; i < n; i++)
        *REG_BITSTREAM = FB_BITSTREAM[i];
    *REG_XIF_OR_PERIPH = FABRIC_MODE_PERIPH;
#endif
}

#ifndef HOST_BUILD
#ifdef FB_LCD_LEAN
#define FAB_SRAMS        5u
#else
#define FAB_SRAMS        7u
#endif
#ifdef FB_ICACHE_FB
#define FAB_WORDS        (FB_SIZE / sizeof(uint32_t))   // shown fb only (other blocks: cache, tags)
#else
#define FAB_WORDS        (FAB_SRAMS * 1024u)    // all fabric SRAMs (vga_framebuffer_periph map)
#endif
#define FAB_SEED         0xA5C3F00Fu
#define FAB_HASH_MULT    0x9E3779B1u
#define CONFIG_WAIT_MAX  1000000u
#define LANE_WORD        0x11223344u
#define LANE_BYTE0       0xA0u
#define LANE_BYTES       4u
#define LANE_BYTE_BITS   8u

// FB_READBACK: fb_selftest writes and reads back all fabric SRAM (default 1). 0: it only waits for
// the configuration; vga_fb_mark default (designer fb CPU reads fail >= 20 MHz on this die, writes
// pass at 25 MHz; Doom only writes the fb). lcd_fifo has no fabric fb (status check only).
// FB_STORE_ONLY: the design answers no loads (fb444h half-rate): no read-back, no I$ invalidate / ready poll.
#ifndef FB_READBACK
#if defined(FB_VGA_MARK) || defined(FB_LCD_FIFO) || FB_STORE_ONLY
#define FB_READBACK 0
#else
#define FB_READBACK 1
#endif
#endif

#if FB_STORE_ONLY && FB_READBACK
#error "FB_STORE_ONLY needs FB_READBACK=0"
#endif

#if FB_READBACK
static bool fab_words(volatile uint32_t *w, uint32_t seed)
{
    for (uint32_t i = 0; i < FAB_WORDS; i++)
        w[i] = (i * FAB_HASH_MULT) ^ seed;
#ifdef FABRIC_PHASE_SETTLE_CYCLES
    cpu_spin_cycles(FABRIC_PHASE_SETTLE_CYCLES);   // Pico may switch project_clk between write and read
#endif
    for (uint32_t i = 0; i < FAB_WORDS; i++)
        if (w[i] != ((i * FAB_HASH_MULT) ^ seed))
            return false;
    return true;
}
#endif

bool fb_selftest(void)
{
    for (uint32_t t = 0; *REG_FABRIC_CONFIG_BUSY; t++)
        if (t == CONFIG_WAIT_MAX)
            return false;
#ifdef FB_LCD_FIFO
    uint32_t s = lcd_status();   // idle, empty FIFO, depth set
    return ((s >> LCD_ST_SLOTS_SHIFT) & LCD_ST_FIELD_MASK) != 0 &&
           (s & ~(LCD_ST_FIELD_MASK << LCD_ST_SLOTS_SHIFT)) == 0;
#elif !FB_READBACK
    return true;
#else
    volatile uint8_t *m = FB_PTR;
    volatile uint32_t *w = (volatile uint32_t *)m;
    if (!fab_words(w, FAB_SEED) || !fab_words(w, ~FAB_SEED))
        return false;
    uint32_t expect = 0;
    w[0] = LANE_WORD;
    for (unsigned b = 0; b < LANE_BYTES; b++) {
        m[b] = (uint8_t)(LANE_BYTE0 + b);
        expect |= (uint32_t)(LANE_BYTE0 + b) << (b * LANE_BYTE_BITS);
    }
    return w[0] == expect;
#endif
}
#endif

#if defined(FB_ICACHE_FB) && !defined(HOST_BUILD)
#define ICF_CTRL         0x00400000u            // R: [0] ready (tags cleared, engine idle)
#define ICF_STAT_READY   1u
#define ICF_CTRL_INVAL   1u                     // W: invalidate (designs with a tag SRAM)
#define ICF_FB_SRAMS     5u                     // tags in the fb tail: last fb SRAM above the shown rows
#define ICF_SRAM_WORDS   1024u
#define ICF_TAG_FIRST    (FB_SIZE / sizeof(uint32_t))
#define ICF_TAG_END      (ICF_FB_SRAMS * ICF_SRAM_WORDS)
#define ICF_HALVES_PER_WORD 2u

// Runs from main flash: nothing in the cache window may execute before these return.
static void icf_wait_config(void)
{
    for (uint32_t t = 0; *REG_FABRIC_CONFIG_BUSY; t++)
        if (t == CONFIG_WAIT_MAX)
            cpu_sleep_forever();
}

// Ready = tags valid (software-cleared designs: after the ctrl bit) and the engine idle.
static void icf_wait_ready(void)
{
    volatile uint32_t *ctrl = (volatile uint32_t *)(FABRIC_BASE + ICF_CTRL);
    for (uint32_t t = 0; !(*ctrl & ICF_STAT_READY); t++)
        if (t == CONFIG_WAIT_MAX)
            cpu_sleep_forever();
}

// Data window setup (e.g. zero its .bss) by the application, once the window answers.
__attribute__((weak)) void fabric_data_init(void) {}

// Tags in the fb tail ({valid, tag}, 0 = invalid) are cleared by software, then the ctrl bit says
// so (until then every access misses and ready is low); designs with a tag SRAM sweep on it.
// FB_PAL_TAG: the palette shares the tail words (lanes 2-3): clear lanes 0-1 only.
void fb_cache_invalidate(void)
{
#if FB_PAL_TAG
    volatile uint16_t *w = (volatile uint16_t *)FABRIC_BASE;
    for (uint32_t i = ICF_TAG_FIRST; i < ICF_TAG_END; i++)
        w[i * ICF_HALVES_PER_WORD] = 0;
#else
    volatile uint32_t *w = (volatile uint32_t *)FABRIC_BASE;
    for (uint32_t i = ICF_TAG_FIRST; i < ICF_TAG_END; i++)
        w[i] = 0;
#endif
    volatile uint32_t *ctrl = (volatile uint32_t *)(FABRIC_BASE + ICF_CTRL);
    *ctrl = ICF_CTRL_INVAL;
    icf_wait_ready();
}
#endif

#if (FB_PAL_EN || FB_PAL_TAG) && !defined(HOST_BUILD)
#define PAL_CTRL2        0x00400008u     // FB_PAL_EN: W [0] PAL_EN [1] PMODVGA_SWAP (write both)
#define PAL_EN_BIT       1u
#define PAL_SWAP_BIT     2u
#ifndef PMODVGA_SWAP
#define PMODVGA_SWAP     0               // 1: PmodVGA headers plugged the other way round
#endif
#define PAL_EN_BASE      0x00400400u     // FB_PAL_EN: entry i at +4*i, word store
#define PAL_TAG_BASE     0x00004C02u     // FB_PAL_TAG: entry i at +4*i, halfword store (fb block 4 word 0x300+i)
#define PAL_STRIDE       4u
#define PAL_R_SHIFT      8u
#define PAL_G_SHIFT      4u
#define PAL_BYTE_LSB_R   7u              // RGB332 byte as the fb shows it without a palette (fb.h)
#define PAL_BYTE_LSB_G   6u
#define PAL_CH3_TOP      2u              // 3-bit channel -> 4 bits: append the msb
#define PAL_B2_SHIFT     2u              // 2-bit blue -> 4 bits: bb bb

void fb_palette_set(unsigned i, uint32_t rgb444)
{
#if FB_PAL_EN
    *(volatile uint32_t *)(FABRIC_BASE + PAL_EN_BASE + PAL_STRIDE * i) = rgb444;
#else
    *(volatile uint16_t *)(FABRIC_BASE + PAL_TAG_BASE + PAL_STRIDE * i) = (uint16_t)rgb444;
#endif
}

void fb_palette_enable(bool on)
{
#if FB_PAL_EN
    *(volatile uint32_t *)(FABRIC_BASE + PAL_CTRL2) = (on ? PAL_EN_BIT : 0u) | (PMODVGA_SWAP ? PAL_SWAP_BIT : 0u);
#else
    (void)on;
#endif
}

static uint32_t ch3_to_4(uint32_t c3)
{
    return c3 << 1 | c3 >> PAL_CH3_TOP;
}

// Entry i = byte i as the RGB332 fb shows it: 3-bit red/green (2 bits + lsb), 2-bit blue.
void fb_palette_console(void)
{
    for (unsigned i = 0; i < FB_PAL_ENTRIES; i++) {
        uint32_t r = ((i >> FB_RED_SHIFT) & FB_CH_MASK) << 1 | (i >> PAL_BYTE_LSB_R & 1u);
        uint32_t g = ((i >> FB_GREEN_SHIFT) & FB_CH_MASK) << 1 | (i >> PAL_BYTE_LSB_G & 1u);
        uint32_t b = (i >> FB_BLUE_SHIFT) & FB_CH_MASK;
        fb_palette_set(i, ch3_to_4(r) << PAL_R_SHIFT | ch3_to_4(g) << PAL_G_SHIFT | (b << PAL_B2_SHIFT | b));
    }
    fb_palette_enable(false);
}
#endif

#if FB_CFG_RETRY && !defined(HOST_BUILD)
static void fb_load_checked(void)
{
    const uint32_t *w = (const uint32_t *)FB_BITSTREAM;
    uint32_t n = sizeof(FB_BITSTREAM) / sizeof(FB_BITSTREAM[0]);
#if CFG_SKIP_SAME
    if (fab_cfg_keep(w, n)) {           // warm restart, same bitstream: video keeps running
        *REG_XIF_OR_PERIPH = FABRIC_MODE_PERIPH;
        return;
    }
#endif
    if (!fab_cfg_load(w, n))
        cpu_sleep_forever();
    *REG_XIF_OR_PERIPH = FABRIC_MODE_PERIPH;
}
#endif

void fb_init(void)
{
#ifndef FB_DISABLED
#if FB_CFG_RETRY && !defined(HOST_BUILD)
    fb_load_checked();
#else
    fb_load();
#endif
#if defined(FB_ICACHE_FB) && !defined(HOST_BUILD)
    icf_wait_config();
#if !FB_STORE_ONLY
    fb_cache_invalidate();      // tags in the fb tail are garbage after configuration
#endif
    fabric_data_init();
#endif
#if (FB_PAL_EN || FB_PAL_TAG) && !defined(HOST_BUILD)
    fb_palette_console();       // FB_PAL_TAG: entries are garbage after configuration; FB_PAL_EN: PAL_EN 0 + swap bit
#endif
#if defined(FB_LCD_FB) || defined(FB_LCD_LEAN)
    lcd_init();
    lcd_auto(true);
#elif defined(FB_LCD_FIFO)
    lcd_init();
    lcd_palette_fb();
#endif
#endif
}

void fb_pixel(int x, int y, uint8_t colour)
{
#ifndef FB_DISABLED
    if (x < 0 || y < 0 || x >= FB_WIDTH || y >= FB_HEIGHT)
        return;
    FB_PTR[y * FB_WIDTH + x] = colour;
#else
    (void)x; (void)y; (void)colour;
#endif
}

void fb_fill_rect(int x, int y, int w, int h, uint8_t colour)
{
    for (int j = y; j < y + h; j++)
        for (int i = x; i < x + w; i++)
            fb_pixel(i, j, colour);
}

void fb_clear(uint8_t colour)
{
    fb_fill_rect(0, 0, FB_WIDTH, FB_HEIGHT, colour);
}

#ifdef HOST_BUILD
// Same 4x4 scaling + checkerboard dither as the fabric (frame-parity 0).
#define PPM_SCALE   4
#define PPM_MAXVAL  255
#define CH_LEVELS   3

static uint8_t ppm_channel(unsigned level, unsigned lsb, unsigned dither)
{
    if (!lsb && dither && level)
        level--;
    return (uint8_t)(level * PPM_MAXVAL / CH_LEVELS);
}

int fb_write_ppm(const char *path)
{
    FILE *f = fopen(path, "wb");
    if (!f)
        return -1;
    fprintf(f, "P6\n%d %d\n%d\n", FB_WIDTH * PPM_SCALE, FB_HEIGHT * PPM_SCALE, PPM_MAXVAL);
    for (int vy = 0; vy < FB_HEIGHT * PPM_SCALE; vy++) {
        for (int vx = 0; vx < FB_WIDTH * PPM_SCALE; vx++) {
            uint8_t p = host_fb[(vy / PPM_SCALE) * FB_WIDTH + vx / PPM_SCALE];
            unsigned d = (unsigned)(vx ^ vy) & 1u;
            uint8_t rgb[3] = {
                ppm_channel((p >> FB_RED_SHIFT) & FB_CH_MASK, (p >> FB_RED_LSB_SHIFT) & 1u, d),
                ppm_channel((p >> FB_GREEN_SHIFT) & FB_CH_MASK, (p >> FB_GREEN_LSB_SHIFT) & 1u, d),
                ppm_channel((p >> FB_BLUE_SHIFT) & FB_CH_MASK, 1u, d),
            };
            fwrite(rgb, sizeof rgb, 1, f);
        }
    }
    return fclose(f);
}
#endif
