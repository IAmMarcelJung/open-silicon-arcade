// SPDX-License-Identifier: Apache-2.0
// libc_backend.c - DI-OWAS Wolf3D files: the data pack (tools/mkpak.py, common/wolf3d/wpak.h) linked into the image
// (data.S), served read-only by the shared common/libc_rofs.c (also heap); console on UART0 (../owas.c).
#include <stdint.h>

#include "owas_wolf.h"
#include "libc_rofs.h"
#include "wolf3d/wpak.h"
#include "wolf3d/wolf_loading.h"

extern const uint8_t pak_start[];

const void *flash_file_map(const char *path, size_t *len)
{
    return wpak_map(pak_start, path, len);
}

void rofs_event(void)
{
    wolf_loading_event();
}
