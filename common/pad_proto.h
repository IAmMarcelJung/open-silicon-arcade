// SPDX-License-Identifier: Apache-2.0
// pad_proto.h — the SNES pad protocol of every platform (PAD_UART.md): button bits and the packet decoder, fed one
// received byte at a time (Greyhound pad_uart.c polls its FIFO, DI-OWAS feeds it from the UART RX interrupt).
// Packet: PAD_SYNC, mask_lo, mask_hi (upper nibble 0), crc8 (poly 0x07, init 0, over lo and hi).
#ifndef COMMON_PAD_PROTO_H
#define COMMON_PAD_PROTO_H

#include <stdint.h>

// Mask bits: SNES shift order, 1 = pressed.
#define PAD_B       (1u << 0)
#define PAD_Y       (1u << 1)
#define PAD_SELECT  (1u << 2)
#define PAD_START   (1u << 3)
#define PAD_UP      (1u << 4)
#define PAD_DOWN    (1u << 5)
#define PAD_LEFT    (1u << 6)
#define PAD_RIGHT   (1u << 7)
#define PAD_A       (1u << 8)
#define PAD_X       (1u << 9)
#define PAD_L       (1u << 10)
#define PAD_R       (1u << 11)
#define PAD_BUTTONS 12u                  // PAD_B .. PAD_R

#define PAD_SYNC          0xA5u
#define PAD_HI_RESERVED   0xF0u
#define PAD_CRC_POLY      0x07u
#define PAD_CRC_MSB       0x80u
#define PAD_BITS_PER_BYTE 8u

enum { PAD_DEC_SYNC, PAD_DEC_LO, PAD_DEC_HI, PAD_DEC_CRC };   // decoder state: the byte expected next
enum { PAD_DEC_MORE, PAD_DEC_OK, PAD_DEC_BAD };               // pad_decode result

typedef struct { uint8_t st, lo, hi; } pad_dec_t;              // zero = hunting PAD_SYNC

static inline uint8_t pad_crc8(uint8_t crc, uint8_t b)
{
    crc ^= b;
    for (unsigned i = 0; i < PAD_BITS_PER_BYTE; i++)
        crc = (crc & PAD_CRC_MSB) ? (uint8_t)((crc << 1) ^ PAD_CRC_POLY) : (uint8_t)(crc << 1);
    return crc;
}

// One byte. PAD_DEC_OK: a valid packet ended, *mask = its buttons. PAD_DEC_BAD: a byte dropped while hunting
// PAD_SYNC or a packet rejected (CRC / reserved bits); a byte of a misframed packet may be the next SYNC, so the
// hunt resumes from its LO / HI / CRC position.
static inline int pad_decode(pad_dec_t *d, uint8_t b, uint16_t *mask)
{
    switch (d->st) {
    case PAD_DEC_SYNC:
        if (b != PAD_SYNC)
            return PAD_DEC_BAD;
        d->st = PAD_DEC_LO;
        return PAD_DEC_MORE;
    case PAD_DEC_LO:
        d->lo = b;
        d->st = PAD_DEC_HI;
        return PAD_DEC_MORE;
    case PAD_DEC_HI:
        d->hi = b;
        d->st = PAD_DEC_CRC;
        return PAD_DEC_MORE;
    default:
        d->st = PAD_DEC_SYNC;
        if ((d->hi & PAD_HI_RESERVED) || pad_crc8(pad_crc8(0, d->lo), d->hi) != b) {
            if (d->lo == PAD_SYNC) { d->lo = d->hi; d->hi = b; d->st = PAD_DEC_CRC; }
            else if (d->hi == PAD_SYNC) { d->lo = b; d->st = PAD_DEC_HI; }
            else if (b == PAD_SYNC) d->st = PAD_DEC_LO;
            return PAD_DEC_BAD;
        }
        *mask = (uint16_t)(d->lo | (uint16_t)d->hi << PAD_BITS_PER_BYTE);
        return PAD_DEC_OK;
    }
}

#endif
