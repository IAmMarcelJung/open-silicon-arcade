// SPDX-License-Identifier: GPL-2.0-or-later
// SPDX-FileCopyrightText: 2021 Sylvain Munaut
// SPDX-FileCopyrightText: 2026 Marcel Jung
// i_video.c - DI-OWAS video backend: per-frame timing and checksums over the UART.
// The 320x200 8-bit frame is rendered into screens[0] (octal PSRAM).
// DOOM_VGA=1: display on the eFPGA vga_soft scan-out (Tiny VGA Pmod, RGB222). Each finished frame is copied by
// the crypto DMA (bypass mode) into a separate display buffer, so the screen never shows a half-drawn frame;
// the palette is converted to RGB222 into a buffer the soft logic reloads every vertical blanking.
// Without the vga_soft ID (other fabric configuration, owsim) the display stays off.
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "doomdef.h"
#include "doomstat.h"
#include "i_system.h"
#include "v_video.h"
#include "i_video.h"

#include "owas_doom.h"

static uint32_t frame_count;

#if DOOM_VGA
#define VGA_REG(off)       (*(volatile uint32_t *)(0xF1000000UL + (off)))
#define VGA_CTRL           VGA_REG(0x00U)
#define VGA_FRAME_BASE     VGA_REG(0x04U)
#define VGA_PAL_BASE       VGA_REG(0x08U)
#define VGA_ID             VGA_REG(0x10U)
#define VGA_ID_VALUE       0x56474101UL
#define MGR_SLOT0_CTRL     (*(volatile uint32_t *)0xF0001004UL)
#define SLOT_CTRL_PMOD_EN  (1UL << 3)
#define SLOT_CTRL_DECOUPLE 0x3UL      // reset state: decouple request + force
#define CRYPTO_REG(off)    (*(volatile uint32_t *)(0xF5000000UL + (off)))
#define CRYPTO_CTRL        CRYPTO_REG(0x00U)
#define CRYPTO_SRC_ADDR    CRYPTO_REG(0x50U)
#define CRYPTO_DST_ADDR    CRYPTO_REG(0x54U)
#define CRYPTO_DMA_BLOCKS  CRYPTO_REG(0x58U)   // 16 B blocks
#define CRYPTO_GO          CRYPTO_REG(0x5CU)
#define CRYPTO_DMA_STATUS  CRYPTO_REG(0x60U)
#define CRYPTO_CTRL_BYPASS 0x2U
#define DMA_ST_DONE        0x2U
#define DMA_ST_ERROR       0x4U
#define DMA_POLL_LIMIT     1000000U

static int vga_on;
static byte *vga_frame;        // display buffer (64 B aligned)
static volatile byte *vga_pal; // 256 RGB222 entries (64 B aligned)

// 0..255 -> 0..3, rounded
static inline uint32_t to2(uint32_t v) { return (v * 3U + 127U) / 255U; }

// VGA_LUT_BYPASS (default 0): workaround for VGA bitstreams with the first vga_soft (RD_LAT 1). The act SRAM data
// reaches it 2 cycles later than it assumes, so its palette lookup is skipped and the line-buffer byte goes out as
// RGB222 (fixed in vga_soft RD_LAT 3). The CPU therefore converts each frame (index -> RGB222 via rgb_lut), and the palette in memory holds
// i & 3 in every entry i, which makes the misaligned lookup pick the current pixel's own byte lane.
#ifndef VGA_LUT_BYPASS
#define VGA_LUT_BYPASS 0
#endif
#if VGA_LUT_BYPASS
static byte rgb_lut[256] FAST_BSS;
static byte vga_line[SCREENWIDTH] FAST_BSS __attribute__((aligned(4)));

// code in SRAM0 (instruction fetch from PSRAM would cost ~4x)
__attribute__((noinline, section(".sram0.vga_copy_frame"))) static void vga_copy_frame(void)
{
    const byte *src = screens[0];
    byte *dst = vga_frame;
    for (int y = 0; y < SCREENHEIGHT; y++, src += SCREENWIDTH, dst += SCREENWIDTH) {
        memcpy(vga_line, src, SCREENWIDTH);          // PSRAM -> SRAM1, word bursts
        byte *p = vga_line;
        for (int x = 0; x < SCREENWIDTH; x += 4, p += 4) {
            p[0] = rgb_lut[p[0]]; p[1] = rgb_lut[p[1]]; p[2] = rgb_lut[p[2]]; p[3] = rgb_lut[p[3]];
        }
        memcpy(dst, vga_line, SCREENWIDTH);          // SRAM1 -> display buffer
    }
}
#else
static void vga_copy_frame(void)
{
    CRYPTO_CTRL = CRYPTO_CTRL_BYPASS;
    CRYPTO_SRC_ADDR = (uint32_t)screens[0];
    CRYPTO_DST_ADDR = (uint32_t)vga_frame;
    CRYPTO_DMA_BLOCKS = SCREENWIDTH * SCREENHEIGHT / 16;
    CRYPTO_GO = 1U;
    // wait (~3 ms): the next frame must not be drawn into screens[0] while it is copied
    for (uint32_t polls = 0; polls < DMA_POLL_LIMIT; polls++) {
        uint32_t st = CRYPTO_DMA_STATUS;
        if (st & DMA_ST_ERROR) {
            printf("VGA: DMA error 0x%lx, display off\n", (unsigned long)st);
            vga_on = 0;
            return;
        }
        if (st & DMA_ST_DONE)
            return;
    }
    printf("VGA: DMA timeout, display off\n");
    vga_on = 0;
}
#endif
#endif

void I_InitGraphics(void)
{
    usegamma = 0;
#if DOOM_VGA
    // couple the slot first: after reset it is decoupled (SLOT_CTRL[1:0] = 11) and a fabric access faults
    MGR_SLOT0_CTRL = SLOT_CTRL_PMOD_EN;
    uint32_t id = VGA_ID;
    if (id != VGA_ID_VALUE) {
        printf("VGA: no vga_soft (ID 0x%08lx), display off\n", (unsigned long)id);
        MGR_SLOT0_CTRL = SLOT_CTRL_DECOUPLE;
        return;
    }
    vga_frame = I_AllocLow(SCREENWIDTH * SCREENHEIGHT);
    vga_pal = I_AllocLow(256);
    for (int i = 0; i < 256; i++)
        vga_pal[i] = VGA_LUT_BYPASS ? (byte)(i & 3) : 0;
    VGA_FRAME_BASE = (uint32_t)vga_frame;
    VGA_PAL_BASE = (uint32_t)vga_pal;
    VGA_CTRL = 1U;
    vga_on = 1;
    printf("VGA: on, frame 0x%08lx palette 0x%08lx\n", (unsigned long)(uint32_t)vga_frame,
           (unsigned long)(uint32_t)vga_pal);
#endif
}

void I_ShutdownGraphics(void)
{
}

void I_SetPalette(byte *palette)
{
#if DOOM_VGA
    if (vga_on) {
        // RGB222 = R1 R0 G1 G0 B1 B0 (usegamma = 0: no gamma table)
        for (int i = 0; i < 256; i++, palette += 3) {
            byte c = (byte)((to2(palette[0]) << 4) | (to2(palette[1]) << 2) | to2(palette[2]));
#if VGA_LUT_BYPASS
            rgb_lut[i] = c;
#else
            vga_pal[i] = c;
#endif
        }
    }
#else
    (void)palette;   // no display; the palette does not change the frame checksum
#endif
}

void I_UpdateNoBlit(void)
{
}

// Frame boundary: FT = frames and cycles since the last FT line (its own UART time excluded)
void I_FinishUpdate(void)
{
    frame_count++;
#if DOOM_VGA
    if (vga_on)
        vga_copy_frame();
#endif
#if FRAME_CRC
    // keyed by gametic, first frame of the tic: the number of wipe frames depends on the speed (real time)
    static int crc_tic = -1;
    if (gametic > 0 && (gametic % FRAME_CRC) == 0 && gametic != crc_tic) {
        crc_tic = gametic;
        printf("FC %d %08lx\n", gametic,
               (unsigned long)crc32_buf(screens[0], SCREENWIDTH * SCREENHEIGHT));
    }
#endif
#if FRAME_LOG
    static uint64_t last;
    static uint32_t last_frame;
    static int last_tic;
    if ((frame_count % FRAME_LOG) == 0U) {
        uint64_t now = cpu_cycles();
        if (last != 0U)
            printf("FT %d %lu %lu\n", last_tic, (unsigned long)(frame_count - last_frame),
                   (unsigned long)(now - last));
        last_tic = gametic;
        last_frame = frame_count;
        last = cpu_cycles();
    }
#endif
}

void I_WaitVBL(int count)
{
    (void)count;
}

void I_ReadScreen(byte *scr)
{
    memcpy(scr, screens[0], SCREENWIDTH * SCREENHEIGHT);
}
