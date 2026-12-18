#ifndef VIDEO_OUT_H
#define VIDEO_OUT_H
/* video_out.h — ExoTiny pixel output for i_video.c: RGB565 tables, one 32-bit SPI word = the two shown pixels
 * (bytes 0 and 2 of a screens[0] word, high half first). Not polled: one loop iteration is far longer than
 * LCD_WORD_CLK. */

#include <stdint.h>
#include "exotiny.h"

#define VIDEO_BYTE_MASK 0xFFU
#define VIDEO_SRC_HI    16U   /* byte 2 of the source word */
#define VIDEO_PX_HI     16U   /* first pixel in the high half of the SPI word */

static uint32_t pal_hi[DOOM_PALETTE_ENTRIES], pal_lo[DOOM_PALETTE_ENTRIES];

static inline void video_pal_set(unsigned i, uint32_t rgb565)
{
    pal_hi[i] = rgb565 << VIDEO_PX_HI;
    pal_lo[i] = rgb565;
}

static inline void video_put(uint32_t w)
{
    REG_SPIDATA = pal_hi[w & VIDEO_BYTE_MASK] | pal_lo[(w >> VIDEO_SRC_HI) & VIDEO_BYTE_MASK];
}

#endif
