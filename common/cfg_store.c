// cfg_store.c — persistent settings record in the boot flash (format: CONFIG.md), read via XIP.
#include "cfg_store.h"

#define CRC32_POLY      0xEDB88320u   // reflected IEEE
#define CRC32_INIT      0xFFFFFFFFu
#define BITS_PER_BYTE   8u
#define OFF_MAGIC       0u
#define OFF_VERSION     4u
#define OFF_SIZE        5u
#define OFF_SFX_VOL     6u
#define OFF_MUSIC_VOL   7u
#define CRC_LEN         4u
#define CFG_SIZE_MAX    256u          // sanity bound on the size byte

uint32_t cfg_crc32(const void *p, unsigned n)
{
    const uint8_t *b = p;
    uint32_t c = CRC32_INIT;
    while (n--) {
        c ^= *b++;
        for (unsigned k = 0; k < BITS_PER_BYTE; k++)
            c = c & 1u ? (c >> 1) ^ CRC32_POLY : c >> 1;
    }
    return ~c;
}

static uint32_t le32(const volatile uint8_t *b)
{
    uint32_t v = 0;
    for (unsigned i = 0; i < CRC_LEN; i++)
        v |= (uint32_t)b[i] << (BITS_PER_BYTE * i);
    return v;
}

bool cfg_load(cfg_t *c)
{
    const volatile uint8_t *r = (const volatile uint8_t *)CFG_FLASH_ADDR;
    unsigned size = r[OFF_SIZE];
    if (le32(r + OFF_MAGIC) != CFG_MAGIC || r[OFF_VERSION] < CFG_VERSION || size < CFG_REC_SIZE ||
        size > CFG_SIZE_MAX)
        return false;
    if (cfg_crc32((const void *)r, size - CRC_LEN) != le32(r + size - CRC_LEN))   // XIP: read in place
        return false;
    c->sfx_vol = r[OFF_SFX_VOL];
    c->music_vol = r[OFF_MUSIC_VOL];
    return true;
}

unsigned cfg_sfx_vol(unsigned def)
{
    cfg_t c;
    return cfg_load(&c) && c.sfx_vol <= CFG_VOL_MAX ? c.sfx_vol : def;
}
