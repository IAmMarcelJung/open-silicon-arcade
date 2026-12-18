// id_pm_flash.cpp — page manager on the VSWAP read in place from flash (replaces id_pm.cpp,
// which mallocs and copies all 725 KB). tools/vswap_flash.py pre-pads the file exactly like the
// original PM_Startup (2-byte aligned sprite pages + last page, no sparse pages), so page i spans
// offset[i] .. offset[i+1] and the pages are used as they lie.
#include "wl_def.h"

extern "C" const void *flash_file_map(const char *path, size_t *len);

#define VSWAP_HDR_WORDS 3   // ChunksInFile, PMSpriteStart, PMSoundStart

int ChunksInFile;
int PMSpriteStart;
int PMSoundStart;
bool PMSoundInfoPagePadded = false;   // only the (removed) digi sound code reads it
uint8_t **PMPages;

void PM_Startup()
{
    char fname[13 + sizeof(DATADIR)] = DATADIR "vswap.";
    strcat(fname, extension);

    size_t len;
    const uint8_t *file = (const uint8_t *)flash_file_map(fname, &len);
    if (!file)
        CA_CannotOpen(fname);

    const word *hdr = (const word *)file;
    ChunksInFile = hdr[0];
    PMSpriteStart = hdr[1];
    PMSoundStart = hdr[2];
    const uint8_t *pageOffsets = file + VSWAP_HDR_WORDS * sizeof(word);   // 2-byte aligned: memcpy

    PMPages = (uint8_t **)malloc((ChunksInFile + 1) * sizeof(uint8_t *));
    CHECKMALLOCRESULT(PMPages);
    for (int i = 0; i < ChunksInFile; i++)
    {
        uint32_t offs;
        memcpy(&offs, pageOffsets + i * sizeof(offs), sizeof(offs));
        PMPages[i] = (uint8_t *)file + offs;
    }
    PMPages[ChunksInFile] = (uint8_t *)file + len;
}

void PM_Shutdown()
{
    free(PMPages);
}
