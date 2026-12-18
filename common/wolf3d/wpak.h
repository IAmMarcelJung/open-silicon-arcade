// SPDX-License-Identifier: Apache-2.0
// wpak.h — the Wolf3D data pack (tools/mkpak.py) of every platform: "WPAK", file count, then per file {name (lower
// case, NUL padded), offset from the pack start, size}. Greyhound keeps it in the boot flash, DI-OWAS links it in.
#ifndef COMMON_WPAK_H
#define COMMON_WPAK_H

#include <ctype.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#define WPAK_MAGIC    0x4B415057u
#define WPAK_NAME_MAX 16

struct wpak_file {
    char     name[WPAK_NAME_MAX];
    uint32_t offset;
    uint32_t size;
};

struct wpak {
    uint32_t         magic;
    uint32_t         n_files;
    struct wpak_file file[];
};

// The file for path in the pack (last path component, compared without case: the game asks for "VSWAP.WL1", the
// pack stores "vswap.wl1"), NULL if none; *len = its size.
static inline const void *wpak_map(const void *pack, const char *path, size_t *len)
{
    const struct wpak *p = (const struct wpak *)pack;
    const char *base = strrchr(path, '/');
    base = base ? base + 1 : path;
    if (p->magic != WPAK_MAGIC)
        return NULL;
    for (uint32_t i = 0; i < p->n_files; i++) {
        const char *n = p->file[i].name;
        unsigned k = 0;
        while (k < WPAK_NAME_MAX && n[k] && tolower((unsigned char)base[k]) == n[k])
            k++;
        if (base[k] == '\0' && (k == WPAK_NAME_MAX || n[k] == '\0')) {
            *len = p->file[i].size;
            return (const uint8_t *)pack + p->file[i].offset;
        }
    }
    return NULL;
}

#endif
