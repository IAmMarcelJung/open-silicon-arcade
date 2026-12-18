// SPDX-License-Identifier: GPL-2.0-or-later
// SPDX-FileCopyrightText: 2021 Sylvain Munaut
// SPDX-FileCopyrightText: 2026 Marcel Jung
// libc_backend.c - DI-OWAS Doom files: the WAD linked into the image (wad.S), served read-only by the shared
// common/libc_rofs.c (also heap); console on UART0 (../owas.c).
#include <stdint.h>
#include <string.h>

#include "owas_doom.h"
#include "libc_rofs.h"

#define WAD_NAME "doom1.wad"               // riscv/d_main.c: the shareware IWAD

extern const uint8_t wad_start[], wad_end[];

const void *flash_file_map(const char *path, size_t *len)
{
    if (strcmp(path, WAD_NAME) != 0)
        return NULL;
    *len = (size_t)(wad_end - wad_start);
    return wad_start;
}
