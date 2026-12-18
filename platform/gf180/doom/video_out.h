#ifndef VIDEO_OUT_H
#define VIDEO_OUT_H
/* video_out.h — gf180 pixel output for i_video.c (platform/heichips/doom): the two shown pixels of a screens[0]
 * word are bytes 0 and 2. PAL=1: palette port (index bytes, the SoC sends RGB565); PAL=0: RGB565 from a table,
 * hi then lo byte on the LCD SPI. */

#include <stdint.h>
#include "gf180.h"

#define VIDEO_BYTE_MASK 0xFFU
#define VIDEO_SRC_HI    16U   /* byte 2 of the source word */
#define VIDEO_BYTE_BITS 8U

#if GF180_PAL
static inline void video_pal_set(unsigned i, uint32_t rgb565)
{
    GF_PAL_ADR = (uint8_t)i;
    GF_PAL_DATA = (uint8_t)(rgb565 >> VIDEO_BYTE_BITS);
    GF_PAL_DATA = (uint8_t)rgb565;
}

static inline void video_put(uint32_t w)
{
    GF_PIX = (uint8_t)w;
    GF_PIX = (uint8_t)(w >> VIDEO_SRC_HI);
}

/* VIDEO_SCALE 2 (i_video.c): each shown pixel twice, a a b b */
#define VIDEO_PUT_X2
static inline void video_put_x2(uint32_t w)
{
    uint8_t a = (uint8_t)w, b = (uint8_t)(w >> VIDEO_SRC_HI);
    GF_PIX = a;
    GF_PIX = a;
    GF_PIX = b;
    GF_PIX = b;
}

/* VIDEO_BAR_FULL (i_video.c): all 4 pixels of a source word, in order */
#define VIDEO_PUT_X1
static inline void video_put_x1(uint32_t w)
{
    GF_PIX = (uint8_t)w;
    GF_PIX = (uint8_t)(w >> VIDEO_BYTE_BITS);
    GF_PIX = (uint8_t)(w >> VIDEO_SRC_HI);
    GF_PIX = (uint8_t)(w >> (VIDEO_SRC_HI + VIDEO_BYTE_BITS));
}

/* VIDEO_ROWASM: whole-row senders, same bytes. A pixel write waits for the SPI (NB_PIX_BUSY clocks per pixel), the
 * loads and loop work are scheduled between the writes. words even; reads one word past the end (plain RAM). */
#ifndef VIDEO_ROWASM
#define VIDEO_ROWASM 0
#endif
#if VIDEO_ROWASM
#define VIDEO_WORD_BYTES 4
#define VIDEO_ROW_STEP 2   /* source words per loop pass: row lengths are multiples */
#define VIDEO_ROW_STEP_BYTES (VIDEO_ROW_STEP * VIDEO_WORD_BYTES)

/* video_put_x2 over a row: a a b b per word */
#define VIDEO_ROW_X2
static inline void video_row_x2(const uint32_t *src, unsigned words)
{
    const uint32_t *end = src + 1 + words;
    uint32_t w0 = *src++, w1, t;
    volatile uint8_t *pix = &GF_PIX;
    __asm__ volatile(
        "1: sb   %[w0], 0(%[pix])\n"
        "   lw   %[w1], 0(%[p])\n"
        "   sb   %[w0], 0(%[pix])\n"
        "   srli %[t], %[w0], %[hi]\n"
        "   sb   %[t], 0(%[pix])\n"
        "   addi %[p], %[p], %[step]\n"
        "   sb   %[t], 0(%[pix])\n"
        "   sb   %[w1], 0(%[pix])\n"
        "   lw   %[w0], %[prev](%[p])\n"
        "   sb   %[w1], 0(%[pix])\n"
        "   srli %[t], %[w1], %[hi]\n"
        "   sb   %[t], 0(%[pix])\n"
        "   sb   %[t], 0(%[pix])\n"
        "   bne  %[p], %[end], 1b\n"
        : [w0] "+&r"(w0), [w1] "=&r"(w1), [t] "=&r"(t), [p] "+&r"(src)
        : [pix] "r"(pix), [end] "r"(end), [lo] "i"(VIDEO_BYTE_BITS), [hi] "i"(VIDEO_SRC_HI),
          [top] "i"(VIDEO_SRC_HI + VIDEO_BYTE_BITS), [step] "i"(VIDEO_ROW_STEP_BYTES), [prev] "i"(-VIDEO_WORD_BYTES)
        : "memory");
}

/* video_put_x1 over a row: bytes 0 1 2 3 per word */
#define VIDEO_ROW_X1
static inline void video_row_x1(const uint32_t *src, unsigned words)
{
    const uint32_t *end = src + 1 + words;
    uint32_t w0 = *src++, w1, a1 = w0 >> VIDEO_BYTE_BITS, a2, a3, b1, b2, b3;
    volatile uint8_t *pix = &GF_PIX;
    __asm__ volatile(
        "1: sb   %[w0], 0(%[pix])\n"
        "   srli %[a2], %[w0], %[hi]\n"
        "   srli %[a3], %[w0], %[top]\n"
        "   sb   %[a1], 0(%[pix])\n"
        "   lw   %[w1], 0(%[p])\n"
        "   sb   %[a2], 0(%[pix])\n"
        "   srli %[b1], %[w1], %[lo]\n"
        "   addi %[p], %[p], %[step]\n"
        "   sb   %[a3], 0(%[pix])\n"
        "   srli %[b2], %[w1], %[hi]\n"
        "   srli %[b3], %[w1], %[top]\n"
        "   sb   %[w1], 0(%[pix])\n"
        "   lw   %[w0], %[prev](%[p])\n"
        "   sb   %[b1], 0(%[pix])\n"
        "   srli %[a1], %[w0], %[lo]\n"
        "   sb   %[b2], 0(%[pix])\n"
        "   sb   %[b3], 0(%[pix])\n"
        "   bne  %[p], %[end], 1b\n"
        : [w0] "+&r"(w0), [w1] "=&r"(w1), [a1] "+&r"(a1), [a2] "=&r"(a2), [a3] "=&r"(a3), [b1] "=&r"(b1),
          [b2] "=&r"(b2), [b3] "=&r"(b3), [p] "+&r"(src)
        : [pix] "r"(pix), [end] "r"(end), [lo] "i"(VIDEO_BYTE_BITS), [hi] "i"(VIDEO_SRC_HI),
          [top] "i"(VIDEO_SRC_HI + VIDEO_BYTE_BITS), [step] "i"(VIDEO_ROW_STEP_BYTES), [prev] "i"(-VIDEO_WORD_BYTES)
        : "memory");
}
#endif
#else
static uint16_t pal565[DOOM_PALETTE_ENTRIES];

static inline void video_pal_set(unsigned i, uint32_t rgb565)
{
    pal565[i] = (uint16_t)rgb565;
}

static inline void video_put(uint32_t w)
{
    uint32_t a = pal565[w & VIDEO_BYTE_MASK], b = pal565[(w >> VIDEO_SRC_HI) & VIDEO_BYTE_MASK];
    GF_SPI = (uint8_t)(a >> VIDEO_BYTE_BITS);
    GF_SPI = (uint8_t)a;
    GF_SPI = (uint8_t)(b >> VIDEO_BYTE_BITS);
    GF_SPI = (uint8_t)b;
}
#endif

#endif
