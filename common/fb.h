// fb.h — framebuffer of the designer's vga_framebuffer_periph fabric design.
// 160x120, 1 byte/px at FABRIC_BASE + y*160 + x, each shown as 4x4 VGA pixels.
// Pixel byte: [7] red lsb, [6] green lsb, [5:4] red, [3:2] green, [1:0] blue.
// A clear lsb shows the channel one step darker on a checkerboard (dither).
#ifndef COMMON_FB_H
#define COMMON_FB_H

#include <stdbool.h>
#include <stdint.h>

#define FB_WIDTH  160
#define FB_HEIGHT 120
#define FB_SIZE   (FB_WIDTH * FB_HEIGHT)

#define FB_RED_LSB_SHIFT   7
#define FB_GREEN_LSB_SHIFT 6
#define FB_RED_SHIFT       4
#define FB_GREEN_SHIFT     2
#define FB_BLUE_SHIFT      0
#define FB_CH_MASK         3

// 2-bit channels, lsbs set (no dither).
#define FB_RGB(r, g, b) ((uint8_t)((1u << FB_RED_LSB_SHIFT) | (1u << FB_GREEN_LSB_SHIFT) | \
                                   ((r) << FB_RED_SHIFT) | ((g) << FB_GREEN_SHIFT) |      \
                                   ((b) << FB_BLUE_SHIFT)))

#define FB_BLACK  ((uint8_t)0)
#define FB_WHITE  FB_RGB(3, 3, 3)
#define FB_GREY   FB_RGB(1, 1, 1)
#define FB_RED    FB_RGB(3, 0, 0)
#define FB_GREEN  FB_RGB(0, 3, 0)
#define FB_BLUE   FB_RGB(0, 0, 3)
#define FB_YELLOW FB_RGB(3, 3, 0)
#define FB_CYAN   FB_RGB(0, 3, 3)

// Load the bitstream (CPU -> REG_BITSTREAM) and route the CPU bus to CPU_IF.
void fb_init(void);
// Same, also in FB_DISABLED builds (clock-sweep fabric check).
void fb_load(void);
// FB_ICACHE_FB: invalidate the fabric code + data caches (after writing code through the window)
// and wait until they answer again. Runs from main flash.
void fb_cache_invalidate(void);
// After fb_load: wait for config done, write/read back all 28 KB of fabric SRAM + byte lanes.
// Clobbers the picture. false = config stuck or a mismatch.
bool fb_selftest(void);
void fb_clear(uint8_t colour);
void fb_fill_rect(int x, int y, int w, int h, uint8_t colour);
void fb_pixel(int x, int y, uint8_t colour);
// Byte pointer to the framebuffer (fabric SRAM, or a RAM array on host builds).
volatile uint8_t *fb_mem(void);

#if FB_PAL_EN || FB_PAL_TAG
// Hardware palette (RGB444 designs): fb byte = index, entry = 0x0RGB ([11:8] R, [7:4] G, [3:0] B).
// FB_PAL_EN (D1 fb444_d1): write-only entries, PAL_EN in ctrl word 2 (0 = fb byte shown as RGB332).
// FB_PAL_TAG (D2 icache_fb_p8dp): entries in the I$ tag tail (halfword lanes 2-3), always palette mode.
#define FB_PAL_ENTRIES 256u
void fb_palette_set(unsigned i, uint32_t rgb444);
void fb_palette_enable(bool on);   // FB_PAL_EN: PAL_EN (all 256 entries written first); FB_PAL_TAG: no-op
void fb_palette_console(void);     // the RGB332 look of the console colours (fb_init, error screens)
#endif

#ifdef HOST_BUILD
// Dump the framebuffer as a binary PPM (host checks only).
int fb_write_ppm(const char *path);
#endif

#endif
