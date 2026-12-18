// cfg_store.h — persistent settings record in the boot flash (format: CONFIG.md).
// Written only from the laptop (pico.mk set-volume): the SoC XIP controller is read-only.
#ifndef COMMON_CFG_STORE_H
#define COMMON_CFG_STORE_H

#include <stdbool.h>
#include <stdint.h>

#ifndef CFG_FLASH_ADDR
#define CFG_FLASH_ADDR  0x3FF000u   // last 4 KB sector of the 4 MB boot flash
#endif
#define CFG_MAGIC       0x46434847u // "GHCF"
#define CFG_VERSION     1u
#define CFG_REC_SIZE    16u         // v1 record incl. CRC; later versions only grow
#define CFG_UNSET       0xFFu       // field not set: build default
#define CFG_VOL_MAX     15u         // volumes 0..15, linear, 8 = the original level

typedef struct {
    uint8_t sfx_vol;    // 0..CFG_VOL_MAX or CFG_UNSET
    uint8_t music_vol;  // reserved
} cfg_t;

// true: valid record at CFG_FLASH_ADDR, *c filled (fields may be CFG_UNSET); false: *c untouched.
bool cfg_load(cfg_t *c);
// sfx volume from the record, else def.
unsigned cfg_sfx_vol(unsigned def);
uint32_t cfg_crc32(const void *p, unsigned n);   // CRC-32 IEEE (zlib.crc32)

#endif
