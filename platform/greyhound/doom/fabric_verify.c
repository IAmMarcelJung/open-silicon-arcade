/*
 * fabric_verify.c — CODE_LOAD=copy boot diagnostic (FABRIC_VERIFY=1): after the code copy,
 * read the code window back against its flash copy (bad words per 64 KB), then probe the
 * store address bits (distinct words at power-of-two offsets, invalidate, read back), show
 * the result on the console for FV_HOLD_S seconds and continue booting.
 * Runs from flash (FABRIC_FLASH); the console code it calls sits in the window above 64 KB.
 */
#ifdef FABRIC_VERIFY

#include <stdint.h>

#include "cpu.h"
#include "fb.h"
#include "fbcon.h"
#include "greyhound_v1.h"

#define FV_BLOCK_BITS 16                    /* report granularity: 64 KB */
#define FV_BLOCKS     2                     /* window code < 128 KB */
#define FV_SEED       0xC0DE0000u           /* probe word = seed | probe index */
#define FV_HOLD_S     20u                   /* seconds the result stays on screen */
#define FV_HEX_OFF    5                     /* hex digits of a window offset */
#define FV_HEX_WORD   8
#define FV_HEX_BITS   4
#define FV_HEX_MASK   0xFu
#define FV_NONE       0xFFFFFFFFu

extern uint32_t _sifabric_text[], _sfabric_text[], _efabric_text[];

void fb_cache_invalidate(void);

static const uint32_t fv_probe[] = { 0x0, 0x100, 0x1000, 0x8000, 0x10000, 0x20000, 0x40000, 0x80000 };
#define FV_PROBES_ALL (sizeof fv_probe / sizeof fv_probe[0])

// Probes inside the code window (FAB_CODE_BITS): offsets above it alias by design.
static uint32_t fv_probes(void)
{
    uint32_t n = 0;
    while (n < FV_PROBES_ALL && fv_probe[n] < FAB_WIN_SIZE)
        n++;
    return n;
}

static void fv_hex(uint32_t v, int digits)
{
    char s[FV_HEX_WORD + 1];
    for (int i = digits - 1; i >= 0; i--, v >>= FV_HEX_BITS)
        s[i] = "0123456789ABCDEF"[v & FV_HEX_MASK];
    s[digits] = 0;
    fbcon_puts(s);
}

static volatile uint32_t *fv_win(uint32_t off)
{
    return (volatile uint32_t *)((uintptr_t)_sfabric_text + off);
}

void fabric_code_verify(void)
{
    uint32_t words = (uint32_t)(_efabric_text - _sfabric_text);
    uint32_t bad[FV_BLOCKS] = { 0 }, first[FV_BLOCKS], got[FV_BLOCKS];

    for (int b = 0; b < FV_BLOCKS; b++)
        first[b] = FV_NONE;
    for (uint32_t i = 0; i < words; i++) {
        uint32_t off = i * sizeof(uint32_t), b = off >> FV_BLOCK_BITS, w = *fv_win(off);
        if (w != _sifabric_text[i] && b < FV_BLOCKS) {
            if (!bad[b]++) { first[b] = off; got[b] = w; }
        }
    }

    /* address-bit probe: write all, invalidate, read all */
    const uint32_t probes = fv_probes();
    uint32_t seen[FV_PROBES_ALL];
    for (uint32_t p = 0; p < probes; p++)
        *fv_win(fv_probe[p]) = FV_SEED | p;
    fb_cache_invalidate();
    for (uint32_t p = 0; p < probes; p++)
        seen[p] = *fv_win(fv_probe[p]);
    /* restore the code under the probes (ascending, as the copy did), invalidate */
    for (uint32_t p = 0; p < probes; p++)
        if (fv_probe[p] / sizeof(uint32_t) < words)
            *fv_win(fv_probe[p]) = _sifabric_text[fv_probe[p] / sizeof(uint32_t)];
    fb_cache_invalidate();

    fbcon_init();
    fbcon_puts("WIN VERIFY ");
    fv_hex(words * sizeof(uint32_t), FV_HEX_OFF);
    fbcon_puts("\n");
    for (int b = 0; b < FV_BLOCKS; b++) {
        fbcon_puts("B");
        fv_hex((uint32_t)b, 1);
        fbcon_puts(" BAD ");
        fv_hex(bad[b], FV_HEX_OFF);
        if (bad[b]) {
            fbcon_puts(" @");
            fv_hex(first[b], FV_HEX_OFF);
            fbcon_puts("\n  G ");
            fv_hex(got[b], FV_HEX_WORD);
            fbcon_puts(" E ");
            fv_hex(_sifabric_text[first[b] / sizeof(uint32_t)], FV_HEX_WORD);
        }
        fbcon_puts("\n");
    }
    /* per probe: OK, or the probe whose word was read there (alias), or ?? */
    for (uint32_t p = 0; p < probes; p++) {
        fbcon_puts("P");
        fv_hex(fv_probe[p], FV_HEX_OFF);
        if (seen[p] == (FV_SEED | p)) {
            fbcon_puts(" OK\n");
        } else if ((seen[p] & ~FV_HEX_MASK) == FV_SEED && (seen[p] & FV_HEX_MASK) < probes) {
            fbcon_puts(" =P");
            fv_hex(fv_probe[seen[p] & FV_HEX_MASK], FV_HEX_OFF);
            fbcon_puts("\n");
        } else {
            fbcon_puts(" ?? ");
            fv_hex(seen[p], FV_HEX_WORD);
            fbcon_puts("\n");
        }
    }
    cpu_spin_cycles(F_CPU * FV_HOLD_S);
}

#endif
